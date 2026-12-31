> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Attempt 2 (2026-10-03): plan corrections only

### Current authority and scope

User decisions supplied with this attempt override the original brief's open question:

- **125:** selected B / `qwen_mode: defer_stale`. Qwen-Image-2.1 rows are `not_run: stale_evidence_decision_121`; no editor requalification chain. Retain configuration-only future inclusion. Qwen3.5-2B remains active.
- **126:** only the anchor host for relation on/in and IoU >=0.9 may be partly covered; that area still counts toward occlusion. Every other kept item needs zero overlap; protected regions remain protected.
- **127:** final GPU batch may run while the user is away. C2 BLOCKED does not stop WP8; C02/C05 remain truthful review/unsupported, and approved_scope is never enabled in that branch.

Only the plan and this appended note were edited, at base `5083f0c6d2f0cdd630fbf8a1e6d7822b989ac32a`. Read-only otherwise; no secret/private-image reads, GPU/network/providers/installs/commit/push. Repository handoff-report skill was read and applied. No agent/reviewer or model/effort override was launched here; the assignment's requested model remains Sol 6.1/high, without inventing additional execution metadata.

### Completion report

| Finding / instruction | Plan change |
|---|---|
| F1: dilation replaced by feather; missing calls | Sections 3/5/6/10-12 restore 0/2/4-px dilation, observed-defect subset receipt, band approval, original/dilated/sent masks, new raw/final and profile/job/authority per width; at most sixteen additional generations. Independent feather stays 0. Focused sent-mask/provenance/protection/debit tests and changed-line mutant targets included. |
| F2: audit forwarding scope/order | Sections 2/3/5/6/8/11 keep observation_first_v1 observation/proposal requests SOURCE-only. References use reviewed editor/verifier packets. Remove audit reference projection/allowlist activation; record actual inputs and honest N/W thinking evidence. Later reference-audit task remains after WP8. |
| Selected-B map / 125 | B applied to authority, every Qwen main cell, profiles/composition, manifest/null evidence, budgets/ranking/gallery, hash inventory/checkers, examples/tests/acceptance/handoff. Zero Qwen editor bootstrap/load/calibration/generation/cancel/requalification allocation; six reports remain stale. Later inclusion still configurable. |
| Attribution notes | Numeric ceilings/subset/time and local full-suite-once are PM proposals, not user numeric approval. Per-generation watchdog retains the recorded PM interpretation of 53. Attempt 1's author-evidence paragraph remains historical and unchanged. |
| 126 / C05 | Explicit on/in and anchor IoU >=0.9 only; host overlap remains in union occlusion and all other kept overlap is zero. Preserve plural children in C05 add proposal; child does not bind. Boundary/host-occlusion/plural tests and mutants named. |
| 127 / C2 BLOCKED | Accepted-C2 grounding/continuation and blocked fallback separated. BLOCKED still permits complete selected-B WP8 reporting; C02/C05 review/unsupported, zero placement generations, no approved_scope and null unavailable V08 evidence. Unattended authority retained within all gates. |

**Static checks:** `git rev-parse HEAD` confirmed base; initial `git status --short` showed only the untracked plan. Read required inputs, worktree/parent rules, template/lessons/skill and relevant source/decision slices. Bounded rg and numbered reads checked changed seams: `config.py:4277-4293,4338`, `composite_transport.py:183-205,243-264`, `deterministic_composite.py:505-517`; actual audit inputs at `correction_production.py:783-786`, `audit_service.py:319,339`, `observation_audit.py:293`, `configs/dev.yaml:1079`; C05 metadata at `configs/evaluation/sprint4-cases.yaml:213,226-233`. Explicit citation path/line-bound check: **87 citations, zero missing/out-of-range** (not installed API qualification). Matrix check: **16 case/variant rows, 48 main slots, 32 active slots, 16 precise stale Qwen cells**. PowerShell arithmetic: **45 quality +3 cancel =48 invocations**, including sixteen dilation; quality proxy **10,078 s**, +key qualification **11,459 s /191.0 min**; proxy+full cancel+invocation/key cool-down **501.0 min /8.35 h** before reference/calibration/VLM/SAM/verification/review. BLOCKED: **41 quality +3 cancel =44**, +keys **10,569 s /176.2 min**, analogous schedule **466.2 min /7.77 h**. Unknown phases are separately bounded/reserved. Plan trailing-whitespace count was zero. `git diff --no-index --check -- /dev/null tasks/R2_P7_WP8_PLAN.md` emitted no whitespace diagnostics; exit 1 denotes new-file differences. Final restricted diff/status check verifies only this note and the plan changed.

**Self-review:** checked F1/F2 and every selected-B edit-map item, 126/127, C05 wording, denominators/accounting, configuration ownership and new tests/mutants, permission bands/reference inputs, lifecycle, acceptance and historical/current evidence separation. Existing fresh review is FAIL on Attempt 1; no independent acceptance of Attempt 2 is claimed. Worktree AGENTS/CLAUDE remain synchronized; parent's current editorial revision was read without editing it or changing the historical author check.

**Configuration audit:** None for document-only Attempt 2. Plan section 12 is the proposed inventory; next runtime assignment must copy the template, complete Configuration impact before edits and supply one executed override/failure audit row per changed value. Proposed tests are not executed evidence.

**not_run:** runtime/unit/contract/mutation/lint/type tests, delta independent review, fixture/profile/code edits, installed API/import probes, C2 integration/grounding, validators on private run assets, GPU/models/providers/cloud/network/CI, image scoring, gallery/private publication, commit/push. No scratch tree/server/worker was created; cleanup not applicable, reclaimed bytes 0. No STATUS/implementation/lessons edits. PM may record the transform-versus-actual-input lesson at accepted integration.

### Handoff

- **Current status:** REVIEWING; Attempt 2 corrections complete, B selected, delta-only fresh Sol review pending.
- **What was already done:** F1/F2, full B map, attribution, 126/127 and C05 plural binding fixed; SDXL/FLUX-only slots/call/time/cool-down estimates and configuration/test/mutant contracts recomputed.
- **What the next agent must do:** review corrected findings and changed-line regressions only; after pass PM assigns template-backed implementation with required high-risk reviews, integrates accepted C2 or freezes BLOCKED fallback, completes actual audits/tests/closures before selected qualification and authorized unattended batch/scoring/private delivery. No open user question; recommendation is bounded B execution after these gates.
- **What must not be repeated:** Qwen-Image-2.1 execution/requalification or selection request; audit-reference activation; feather-for-dilation or child-for-children substitution; broad host exemption/omitted host occlusion; approved_scope with C2 BLOCKED; prerequisite reinventory/A01-A03-A08 rework, stale evidence/authority rebinding, held-out tuning, four-reference D2 retry, dropped references, broad mutant/full-suite replay, secret/private-image reads, commit/push or live-quality claims from this plan.
