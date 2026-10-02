# R2 P7: WP8 plan (the 14-case editor comparison), plan only

## Task brief

- **Task name:** R2-P7 WP8 plan.
- **Responsible role:** BA / AI Engineer (planning).
- **Task difficulty and assigned model:** medium-hard planning. Codex, GPT-6.1 Sol (`gpt-6.1-sol`), per decision 90 ("Codex writes the WP8 plan, and a fresh read-only Sol thread reviews it").
- **Reasoning effort and reason:** high. The plan freezes the harness contract, rubric, budgets and evidence bindings that the implementation and the GPU run must follow.
- **Objective:** write an implementation-ready WP8 plan as `tasks/R2_P7_WP8_PLAN.md`. After a fresh Sol review passes, the PM assigns the WP8 harness implementation (decision 122: code before the final GPU batch) and later runs it live. This task writes **no runtime code**.
- **Current status:**
  - There is no WP8 code, plan or rubric.
  - The decision-71 fixture change is not applied: `send_to_editor` is false for C01 (`configs/evaluation/sprint4-cases.yaml:37`) and C13 (`:542`). C08 (`:341`) correctly stays false.
  - The prerequisite inventory is `tasks/R2_B3_WP8_PREREQUISITES.md`, section "WP8".
  - C2 missing-object placement is in review in another worktree. It adds `placement_planning` and the `PLACEMENT_REFINE_V08` call, with `policy.placement_approval: review_required`. Per decision 124b, `approved_scope` may be enabled in dev only after the final batch's live grounding check passes.
- **Decisions to apply (read them in `tasks/STATUS.md`):** 46, 49, 50, 53, 66, 69, 71, 72, 73, 77, 79, 90, 121, 122 and 124b. Also 20, 21 and 36-37 (ranking and thinking after WP8) and 22 (final report).
- **Open user question (do not decide it):** whether WP8 includes Qwen-Image-2.1. Decision 46 lists it, but decision 121 left the six Qwen reports stale to save GPU time; requalifying them takes about 1.75 h of compute. Plan both variants:
  - **(A)** Qwen included, after its requalification chain;
  - **(B)** Qwen rows recorded `not_run` (stale evidence, decision 121).

  The harness must support both without code changes.
- **The plan must specify:**
  1. **The case × route × variant matrix.**
     - Routes: SDXL, FLUX.2 Klein, and Qwen 1536x1024 (decision 46 size).
     - Variants: with and without reference (decision 72). The FLUX reference route runs only if its reference evidence is current (decision 69). Qwen with references reports `unsupported` (decision 73).
     - Each row is labelled `autonomous`, `reviewed plan` (decision 77: missing-object cases C02 and C05, and the reference cases) or `review` (placement routed to review under `review_required`).
     - Truthful `unsupported`, `review` and `no_op` outcomes.
  2. **The fixture change.** The exact decision-71 change: C01 and C13 become `send_to_editor: true`, C08 stays false. Include its fixture tests and the frozen manifest digest procedure.
  3. **Harness architecture.**
     - It runs through the durable correction pipeline and the Images Edit routes with `allow_cloud=false`, reusing `evaluation_cases.py` and `sprint4_evaluation.py` patterns. It is not a parallel pipeline.
     - One heavy model at a time.
     - The decision-53 watchdog applies per generation.
     - The create-only run root and output manifest schema bind: source and reference hashes; route, backend and runtime identity; the settings and profile digests; plan classification; mask, support and composite provenance (raw candidate kept separate from any `deterministic_composite`); latency; cancel-release; and the error or unsupported reason.
     - No retries beyond the approved bounds.
  4. **Reviewed-plan flow.** How reviewed plans are registered (`correction-review-register`) without counting as autonomous success.
  5. **C2 integration.**
     - How the placement cases (C02 and C05) exercise V08 under `review_required`.
     - The live grounding check that gates `approved_scope` in dev (decision 124b): what is measured and the pass criterion.
  6. **Rubric and scoring (decision 79).**
     - A frozen rubric with separate scores for semantic correctness, preservation and naturalness.
     - The scorer identity per score.
     - Codex scores every image if its sandbox can view images; the PM reviews the best and worst cases and a random ~20% (otherwise the PM scores all).
     - No quality claim from schema validity or HTTP success.
  7. **The comparison page (decision 49).** A local HTML file under ignored `runs/`, plus the same content as a private claude.ai artifact.
  8. **Resource plan.**
     - A GPU time estimate per route and in total, using P4b durations.
     - Cool-down and RAM gates (≥ about 17.5 GB free).
     - The order relative to the other final-batch items: requalification of SDXL and FLUX, D2, WP10 and B3.
  9. **Implementation work breakdown** for the next agent: modules, interfaces, CLI, tests, Configuration impact, mutant targets, and the evidence hash closures the harness touches.
  10. **Risks and not_run items.**
- **Constraints and security cautions:**
  - Read-only, except for writing the plan file in this worktree.
  - Never open `.secrets/` or private image bytes; use paths and hashes only.
  - No GPU, network, providers, Gemini or installs.
  - No commit or push.
  - Cite file:line evidence for every existing interface you rely on. Distinguish user decisions from PM proposals.
- **What must not be repeated:** the B3/WP8 prerequisite inventory (reuse it), and the accepted A01/A03/A08 decision-76/78 fixes.

### Configuration impact

None for this planning task: no runtime or profile change is made. The plan must contain a Configuration impact section for the implementation. It names every WP8 setting (case set, routes, variants, budgets, timeouts, run root and output paths, scorer settings) and its validated source of truth, with no hidden defaults.

## Required handoff

Keep the handoff to about one page: the plan path, the key choices, open questions for the user, and **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.
