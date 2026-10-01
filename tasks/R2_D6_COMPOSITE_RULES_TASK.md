# R2 D6: Deterministic-Composite Configuration Rules

Source: [R2 capability audit](R2_CAPABILITY_AUDIT_REPORT.md) item D6. User decision 105 item 4 (2026-10-01) asks for a tracked task. Plan R2 position: after missing-object placement (C2), before the P8 Astra audit. This position is a PM proposal.

## Task brief

- **Task name:** D6, settle the two PM-only deterministic-composite rules.
- **Responsible role:** PM. The user decides the rules. An implementer is needed only if the user picks option B below.
- **Task difficulty and assigned model:** a decision, with no model needed. If option B is chosen, the task is medium and goes to tier 2 (GPT-6.1 Sol first).
- **Reasoning effort and reason:** assigned when option B is chosen.
- **Preloaded skills:** `config-audit` and `handoff-report` when an implementer is assigned.
- **Objective:** turn the two refusals below from "PM decision pending user review" into either approved rules or evidence-backed behaviour.
  1. Configuration loading refuses `correction.review.mode: automatic` while any ordered route uses `deterministic_composite` (`implementation-notes.md` P3-2).
  2. Configuration loading refuses an `ordered_service_ids` list whose routes use different preservation strategies (`implementation-notes.md` P3-4; `docs/editors.md`).
- **Current status:** `PLANNING`. Both refusals are implemented and tested as fail-closed safety rules, but the user never approved them.
- **What was already done:** the capability audit classified both as weak D items. They restrict configuration but do not hide a capability that the evidence supports.
- **Options for the user:**
  - **A. Approve as rules (PM recommendation).** No code change. Record the user decision in STATUS, and drop the "pending user review" wording in `implementation-notes.md` and `docs/editors.md`.
  - **B. Lift the automatic-review refusal.** First bind reviewable composite evidence (source, mask, raw and final hashes, plus the zero-outside-mask check) into the automatic review input. Then add tests for both the accepted and the refused case. The mixed-strategy rule stays unless the user also lifts it.
- **Scope and affected files (option B only):**
  - `src/image_correction/config.py` (review and route validation);
  - the review input assembly;
  - `configs/*.yaml` examples;
  - `docs/editors.md` and `implementation-notes.md`;
  - focused tests.
- **Expected output:** the recorded user decision. For option B, a reviewed candidate as well.
- **Acceptance criteria:**
  - No rule remains labelled "pending user review".
  - For option B, automatic review of a composite route uses bound composite evidence, and a route without that evidence still refuses.
- **Constraints and security cautions:**
  - Never treat a composite as proof that the editor preserved pixels.
  - Do not weaken the zero-mismatch-outside-mask verification.
- **What must not be repeated:** the capability audit itself.

### Configuration impact

Option A: none. Wording only; the validated `correction.review.mode` and `correction.candidate_policy.ordered_service_ids` semantics are unchanged.

Option B changes how `correction.review.mode` is validated for composite routes. That needs a new example profile and a non-default override test.

## Handoff

- **Current status:** `PLANNING`, awaiting the user decision (A or B).
- **What was already done:** the audit and the existing fail-closed implementation.
- **What the next agent must do:** nothing until the user decides.
- **What must not be repeated:** re-auditing the rules.
