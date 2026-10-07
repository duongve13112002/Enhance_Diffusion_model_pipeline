# Implementation Roadmap and Planning Contract

Live plan (documentation release 0.22, 2026-10-07). The approved Sprint 1-6 specifications, the R1 production-reachability remediation and every R2 work-package plan are archived verbatim in [archive/IMPLEMENTATION_PLAN_THROUGH_R2.md](archive/IMPLEMENTATION_PLAN_THROUGH_R2.md); read it for the original sprint contracts and R2 task plans (anchors of old links resolve there). Per-task plans live in the task files under `tasks/`. Status: [STATUS.md](STATUS.md); snapshot: [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). Rules for this file: CLAUDE.md section 3 (modules, interfaces, configuration, failure handling, tests, docs, risks, steps).

## Delivered (summary)

- **Sprints 1-6:** foundation and contracts; local Qwen vision audit service; SAM 3 segmentation and edit-support service; dual editors, verification and executable correction slice; trusted requirement ledger and editor quality recovery; production knowledge and retrieval.
- **R1:** production-reachability remediation, Gemini planner budgeted live work, private FLUX reference evidence, cross-platform CI closure.
- **R2:** editor runtime pins, FLUX.2 Klein and Qwen-Image-2.1 routes, external Images Edit routes, `deterministic_composite`, independent service deployment, reviewed-ledger admission, missing-object placement and reviewed placement execution, WP8 evaluation, B3 cluster smoke, CI hardening. Open R2 leftovers: P8 audit, final report and artifact.

## R3 plan (active)

Approved by user decisions 153-162 (see [DECISIONS_INDEX.md](DECISIONS_INDEX.md)). Every item runs on its own worktree branch; nothing merges into `main` until R2 closes and each branch has passed its required review; one R3 batch merge, then one GPU requalification batch and one CI run.

| Item | Scope | Acceptance essentials |
|---|---|---|
| R3-P bounded drift | `bounded_drift` preservation check, per-route calibration on real labelled data, Qwen condition-size question, NumPy manifest pin | Pre-registered thresholds frozen before any held-out run; no profile selects `bounded_drift` until a route separates; user labels preservation outside the mask |
| A1 prompt compiler | Reference-aware compiler: Qwen indexed, FLUX compact v2, Gemini "IMAGE n OF T", SDXL listener adapters | Qwen evidence v7, FLUX reference projection v2 requalified at merge |
| A2 auto-retrieval route | `POST /knowledge-v1/auto-bundles`, bundle and blob read routes, scoped `correction_retrieval` principal; digest v2 (decision 162c) | Disabled in all profiles until A3/A4/A5; threshold-set digest binds the N060 section 7 fields |
| A3 orchestration | Automatic retrieval in the correction request; `references.mode: off` until calibration; text-only fallback on knowledge outage capped at NEEDS_REVIEW; refuse local-bundle blobs to cloud editors; purge reference bytes (161e); ADD and REPLACE/ATTRIBUTE synthesis behind flags default false (162b) | Two fresh high-risk reviewers; fail-closed prompt-safety allowlist |
| A4/A5 | Threshold calibration and live qualification of reference-guided correction; on/off comparison of ADD synthesis and `on_vlm_mismatch` versus `always` | After A3 |
| E1-E3 EmbeddingGemma 2 | Research note N060, selectable embedding backend in `.venv-embedding-gemma2`, GPU comparison with Qwen embedding (text-text, text-image, latency, VRAM) | Qwen stays default; the user decides any switch |
| R3-STORE-1 | No-clobber publish for `add_artifact` and the audit writer | Mutants killed; scope digests rebound at the batch |
| WeeLLM bump | Pin `f9330d1`, `triton` and `triton-windows`, SDXL and served-route requalification | Phase 1 and phase 2 merge together |
| Residual tasks | `tasks/R3_*` task files (C07 envelope, semantic residuals, depth policy, WP8 harness residuals) | Per task file |

## Delivery order

1. Close R2: P8 audit (Astra), triage, R2 artifact, final report.
2. Review all R3 branches (high-risk items get two reviewers); integrate fixes listed in STATUS "Current state".
3. R3 batch merge into `main`; operator actions at merge (ignored local profile updates, `SERVED_RUNTIME_DISTRIBUTIONS`); lint, mypy and delta tests locally.
4. GPU requalification batch (one heavy model at a time): WeeLLM bump, FLUX, Qwen-Image-2.1, SDXL, served routes, E3 embedding comparison.
5. One push, one Windows plus Ubuntu CI run; fix or revert on `main` before any other push.
