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
- **Current status:** see "User decision 114" below. Before that decision: both refusals are implemented and tested as fail-closed safety rules, but the user never approved them.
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

## User decision 114 (2026-10-02) and assignment

- **Automatic-review refusal:** option B, user-confirmed. Bind composite evidence into automatic acceptance, and lift the configuration refusal only because that runtime gate exists.
- **Mixed-strategy rule:** approved as a rule, user-confirmed. One preservation strategy per `ordered_service_ids`. Only the "PM decision pending user review" wording changes; the code is unchanged.
- **Order:** P4a → D6 → D7 → P4b. `config.py` and `deterministic_composite.py` are inside the served-evidence hash scopes, so D6 must merge before the P4b GPU requalification.

### Assignment

- **Host and model:** Codex CLI, `gpt-6.1-sol`, tier 2 attempt 1 (Sol first by default).
- **Difficulty:** medium to moderately hard. **Risk:** high (evidence binding, automatic acceptance).
- **Reasoning effort:** high, because a wrong gate silently completes a job without human review.
- **Skills:** `config-audit` and `handoff-report` (named in the prompt; Codex has no preload).
- **Review:** a fresh Sol 6.1 and an Opus 5.5 (high-risk rule for Sol work).
- **Base:** main after the P4a merge (`c0b8b96`).

### Required behaviour

1. **Configuration.** `CorrectionSettings.validate_preservation_routes` no longer refuses `review.mode: automatic` with a `deterministic_composite` route. The mixed-strategy refusal and the `production_eligible` refusal (`config.py`, service-level check) stay.
2. **Runtime gate.** In `candidate_coordinator.py`, automatic acceptance of a result whose route uses `deterministic_composite` additionally requires all of the following. Otherwise the job goes to `AWAITING_CANDIDATE_REVIEW` with a new fixed reason code (for example `composite_evidence_unbound`), never `COMPLETED`.
   - `result.composite` is present, its provenance `outcome` is `composited`, and `_has_bound_raw_candidate(result)` holds (source, support mask, raw candidate and final hashes bound to the persisted artifacts).
   - The zero-decoded-pixel mismatch outside the mask was verified for this result. Use the existing composite verification record; do not recompute a weaker check, and do not treat a missing record as a pass.
   - The technical report and the automated checks that produced `PASSED_AUTOMATED_CHECKS` evaluated the composite final (its `final_sha256`), not the raw candidate.
   - The persisted candidate/job record binds the composite provenance, so a later reader can tell that the accepted image is a composite.
   - A `no_op` composite (empty mask) keeps its existing pause behaviour.
3. **Native routes.** Automatic acceptance of `native_only` routes is unchanged.
4. **Never** describe the composite as editor preservation evidence, in code, logs, reason codes or docs.

### Acceptance criteria

- A composite route under `automatic` review completes automatically only with bound, verified composite evidence. Each missing or mismatched element in item 2 routes to review: tracked tests cover each one separately.
- The previous refusal test is replaced by an accepted-load test, and the mixed-strategy and non-production refusals are still tested.
- An example profile (or a documented override in an existing example) shows `automatic` review with a composite route, and a non-default override test loads it.
- No new Python module (hash-scope invariant); `tests/unit/test_evidence_hash_scopes.py` stays green.
- `implementation-notes.md` P3-2 and P3-4 and `docs/editors.md` drop the "pending user review" wording and cite user decision 114.

### Configuration impact

- `correction.review.mode` (`config.py`, `CorrectionReviewSettings` and `CorrectionSettings.validate_preservation_routes`): the value `automatic` becomes valid with `deterministic_composite` routes. Profiles: `configs/dev.yaml` is **not** changed (frozen for P4b); use an example under `configs/` or an override test.
- `correction.candidate_policy.ordered_service_ids` with mixed strategies: unchanged, still refused.
- No new setting. The new reason code is protocol-bound.

## Handoff

- **Current status:** `IMPLEMENTING`, assigned to Sol 6.1 tier 2 attempt 1.
- **What was already done:** the audit, the existing fail-closed implementation and the user decision.
- **What the next agent must do:** implement the required behaviour above in a worktree from `c0b8b96`.
- **What must not be repeated:** re-auditing the rules; reopening the mixed-strategy decision.
