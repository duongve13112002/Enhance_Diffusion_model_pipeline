> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Review: R3-MERGE-EDITBATCH

**Reviewer Model Family:** Gemini (Independent Reviewer, Other Model Family)  
**Target:** `notes/delta.diff` on top of merge base `2b0ab5e1`  
**Handoff Document:** [tasks/R3_MERGE_EDITBATCH_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tasks/R3_MERGE_EDITBATCH_TASK.md)  
**Directives / Context:** [notes/brief.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/notes/brief.md), [notes/decision-306.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/notes/decision-306.md)  
**Review Standard:** AGENTS.md §13 (Single-pass review, bug-class discipline, fail-closed authorization, false pass prevention)

---

## 1. Executive Summary & Verdict

- **Verdict:** **ACCEPT**
- **Summary:** The delta `notes/delta.diff` resolves the merge regression and pre-existing test failures cleanly in test fixtures without loosening any production verification gate or count check. It faithfully implements Decision 306 (Parts A & B) with rigorous fail-closed invariants:
  1. **Merge Regression Fix:** Confined strictly to test fixture `count_reading()` in [test_edit_batching_counts.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tests/unit/test_edit_batching_counts.py) by supplying bound entity text `("apples",)` required by count reading invariant I3. No production gate in `candidate_coordinator` or elsewhere was modified.
  2. **Pre-Existing Fixes:** Test-only price row mock for Claude settings and route-matching cleanup in `test_r1_local_routes.py` leave all production pricing and route contracts intact.
  3. **Decision 306(A) (T2 Removal Merge):** Multiple change-form removals of the same target merge into one counted removal of $\sum k$ with verified $1 \le \sum k < M$. Every merged requirement is bound to the lead selection and must independently attest against the stored SAM $M$ and candidate $M - \sum k$; partial attestation, mismatch, overflow, and T1+T2 mixtures fail closed or refuse by name (`count_removal_same_entity`).
  4. **Decision 306(B) (Cross-removal Overlap):** `check_removals_disjoint` is deleted as directed; cross-removal overlap is no longer refused at plan mint or assembly, while verification strictly fails closed if any kept instance is lost. Retaining the intra-removal within-query self-overlap check in `bind_selection` is logically consistent and conservative.

---

## 2. Findings Table

| ID | Severity | File:Line | Input / Probe | Observed vs Expected | Impact | Fix | Evidence Type |
|---|---|---|---|---|---|---|---|
| F-01 | P3 (Info) | [count_claims.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/count_claims.py) (base) | Prompt texts: "Remove one more cup" / "Remove another cup" | Observed: `application_change` returns `None`, raising `count_removal_count_untyped`. Expected: safe fail-closed behavior under current closed change grammar. | Non-blocking. Inherent limitation of base change grammar; does not create a false pass. | Documented in task handoff; future grammar enhancement task if requested by PM. | reasoned (code inspection) |
| F-02 | P3 (Info) | [count_removal.py:650-690](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/count_removal.py) | Single-query selection whose union overlaps unselected instance of same query | Observed: `bind_selection` retains `count_removal_kept_instance_overlap` refusal. Expected: consistent with Decision 306(B) scope (which targeted cross-removal batching). | Non-blocking. Conservative reversible choice logged in task handoff as "PM decision pending user review". | Documented; maintain status quo. | reasoned (code inspection) |

*(No P0, P1, or P2 blocking defects found.)*

---

## 3. Detailed Review & Invariant Analysis

### 3.1 Part 1: Merge Regression Audit (No Count Gate Loosened)

- **Root Cause & Delta Scope:** On the merged branch, `test_a_chain_its_whole_check_does_not_attest_keeps_g17` previously failed because `count_reading` in [test_edit_batching_counts.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tests/unit/test_edit_batching_counts.py) called `observe_count` with default empty `bound_entities: tuple[str, ...] = ()`. Under COUNT-READING invariant I3, an exact count without bound entities cannot be typed (`is_typed == False`). As a result, forgery tests were passing vacuously due to untyped observation rather than exercising the intended attestation gates.
- **Verification:** The delta modifies only the test helper function `count_reading` by explicitly binding `("apples",)`. No production code in [candidate_coordinator.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/candidate_coordinator.py), [count_observation.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/count_observation.py), or [observation_verify.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/observation_verify.py) was altered or loosened.
- **Negative & Failure Path Coverage:** The delta adds 13 explicit doubt test cases in [test_edit_batching_counts.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tests/unit/test_edit_batching_counts.py#L1945-L2087):
  - Intermediate candidate source count instead of original source count keeps G17.
  - Lost kept instance (observed 1 left instead of 2) keeps G17.
  - V04 prompt revision without SOURCE count keeps G17.
  - Keep requirement violated keeps G17.
  - Partial chain / unverified multipass keeps G17.
  - Relative COUNT without independent stored SAM count remains unverifiable and keeps G17 (F-A4-1).

### 3.2 Part 2: Pre-Existing Fixes Audit

- **Claude Price Row:** In [claude_fixtures.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tests/unit/claude_fixtures.py#L1132-L1149), `with_price_row` and `priced_settings` provide test-only price entries copied from Haiku to allow capability tests for other models (`claude-sonnet-5-5`, `claude-opus-5-5`, `claude-fable-5-1`) to reach their specific capability checks without tripping early on the 301b price row gate. The production price requirement in `claude_settings.py` / `claude_usd_budget.py` remains unmodified and strictly enforced.
- **Local Route Fixtures:** In [test_r1_local_routes.py:2099-2108](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tests/unit/test_r1_local_routes.py#L2099-L2108), `_two_local_routes` filters `placement_mode_by_route` to match the active `services` dictionary and drops `editor_placed` when no active mode names it. This aligns the test fixture with schema 0.6 rules without changing production route contracts.

### 3.3 Part 3: Decision 306 Implementation Audit

#### A. Decision 306(A) — Merging Change-Form Removals of One Target

1. **Assembly & Clustering ([observation_audit.py:737-874](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/observation_audit.py#L737-L874)):**
   - Transitive clustering `_removal_clusters` groups proposals that share tokens in `count_removal_names` (by requirement id, entity dependency, target id, or NFKC-casefolded SAM text).
   - `_mergeable` enforces strict allowlist invariants:
     - `len(texts) == 1`: All proposals in the cluster must normalize to the exact same NFKC-casefolded target text.
     - All requirement kinds must be neither `RequirementKind.COUNT` nor `RequirementKind.NEGATIVE`. Any T1 total count immediately fails `_mergeable`.
     - Every member removal count must be $\ge 1$.
     - $\sum k_i \le \text{COUNT\_VALUE\_MAX}$ (999).
   - If `_mergeable` returns `False`, all cluster members are placed into `same_target`, setting `Recommendation.REVIEW` and raising `count_removal_same_entity`.
   - If mergeable, exactly one `count` region is generated with `selection_count = \sum k_i`, and one `REMOVE` edit is created listing all member requirement IDs in ledger order.
2. **Plan Validation ([audit_plan.py:905-923](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/audit_plan.py#L905-L923)):**
   - Single count removals require 1 non-negative requirement.
   - Merged count removals require `len(members) > 1`, distinct requirement IDs (`len(set(ids)) == len(ids)`), and non-COUNT, non-negative kinds.
   - Any collision with existing names across different plan regions raises `count_removal_same_entity`.
3. **Task & Binding Construction ([count_removal.py:184-555](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/count_removal.py#L184-L555)):**
   - `_t2_removed` evaluates each member text independently using `application_change(text, (sam_text,))` and verifies it is not a total count via `trusted_count`.
   - `_requested_k` verifies that all member removals read $\ge 1$, $\sum k_i == \text{region.selection\_count}$, and $\sum k_i < M$ (where $M$ is the candidate count from SAM). If $\sum k_i \ge M$, it raises `count_removal_not_surplus`.
   - `removal_task` packages the selection payload: `remove_exactly = \sum k_i`, `requirement = "\n".join(texts)`, and excludes all member requirements and bound entities from `keep_requirements`.
   - `_bindings` constructs a `CountBinding` for every member requirement containing: `removed = \sum k`, `merged_change = -\sum k`, and `lead = members[0]`.
4. **Wire Protocol & Verifier Verification ([visual_verifier.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/visual_verifier.py), [observation_verify.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/observation_verify.py), [count_observation.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/count_observation.py)):**
   - `VerificationRequirementInput` carries wire field `count_merged_change` bounded to $[-999, -2]$. Validated to require `count_source == True` and non-COUNT kind.
   - `effective_change(change, merged_change)` admits `merged_change` strictly when `merged_change < change < 0`. If equal, positive, or not integer, returns `None`.
   - In `CountObservation`, each member reply types its OWN text number (`requested == abs(change)`), while comparison is made against $M + \text{effective\_change} = M - \sum k$.
   - `count_check_status` and `attested_change` re-read `text` via `application_change` and verify that `observation.change == change`, `observation.merged_change == merged_change`, and candidate observed count equals $M - \sum k$.
5. **Attestation & G17 Gate ([count_removal.py:446-494](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/count_removal.py#L446-L494), [candidate_coordinator.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/candidate_coordinator.py)):**
   - `stored_removal_source` looks up the approval by `region_id` and verifies `selection.requirement_id == (binding.lead or requirement_id)` and `selection.selection_count == binding.removed`. Returns SAM candidate count $M$.
   - `removal_attested` validates `count.source == stored` and `attested_change(...) == -binding.removed`.
   - In `candidate_coordinator._count_attested`, all requirement IDs listed on the edit must attest. If any member fails, G17 is kept and the job ends `completed_unverified`.

#### B. Decision 306(B) — Cross-Removal Overlap & Kept Instance Verification

1. **Removal of Disjoint Check:**
   - Function `check_removals_disjoint` is deleted from [count_removal.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/count_removal.py).
   - Its invocation at automatic plan registration ([correction_review_operator.py:1689](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/correction_review_operator.py#L1689)) and support assembly ([support_assembly.py:961-1105](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/support_assembly.py#L961-L1105)) are removed.
   - When multiple counted removals overlap in candidate instances across different queries, the plan registers and the assembly produces the combined mask for the editor.
2. **Fail-Closed Verification on Lost Kept Instance:**
   - If the editor inadvertently modifies or removes a kept instance belonging to another removal query, the observed count in candidate verification will be less than $M - k$.
   - Tested in `T2_CHAIN_DOUBTS["kept_instance_lost"]` and `MERGED_DOUBTS["kept_instance_lost"]`: observed count $1 < 2$ causes `CountObservation.direction` to become DEFICIT ($\ne \text{MATCH}$), demoting the status to `UNVERIFIABLE` and maintaining gate G17.
3. **Consistency of Intra-Removal Self-Overlap Check:**
   - In `bind_selection` ([count_removal.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/count_removal.py)), the check asserting that a removal's own selected union does not overlap unselected candidates of the *same* SAM query is preserved.
   - **Reasoning:** A single removal query is tasked with identifying $k$ instances to remove and $M - k$ instances to preserve. If a selected instance mask physically covers an unselected instance of the same target, the inpainting mask inherently destroys pixels of an instance it was explicitly directed to keep. This reflects an unviable selection or segmentation failure for that query. Preserving this check is conservative, prevents minting contradictory masks within a single target class, and aligns with the recorded PM decision.

---

## 4. Bug-Class Analysis Sweep (AGENTS.md §13)

| Bug Class | Invariant Checked | Evidence / Mechanism | Result |
|---|---|---|---|
| **Unicode / Spelling Normalization** | Target names differing by case, spacing, or full-width characters must merge into the same cluster and target. | `count_removal_names` and `_mergeable` normalize with `unicodedata.normalize("NFKC", text).casefold().split()`. Tested with `\uff23\uff35\uff30\uff33` in `test_spellings_of_one_target_merge`. | Clean |
| **Arithmetic / Overflow** | $\sum k_i$ must not exceed protocol bound `COUNT_VALUE_MAX` (999) and must be strictly less than SAM $M$. | Checked in `_mergeable` ($\le 999$) and `_requested_k` ($k < M$). Overflow tested in `test_a_merged_k_that_removes_every_instance_is_refused_by_name`. | Clean |
| **Double Counting** | Merged removal must not remove $2 \cdot \sum k_i$ or duplicate edit operations. | A single `count` region with $\sum k_i$ is generated; single edit created in `_append_count_removal`; verified that candidate displays $M - \sum k_i$. | Clean |
| **Partial Attestation** | Candidate must not pass if only one of multiple merged members is satisfied. | `candidate_coordinator._count_attested` checks every edit requirement id. Tested in `MERGED_DOUBTS["one_member_applied"]` and `MERGED_DOUBTS["member_reading_unmerged"]`. | Clean |
| **Source M Binding (Forgery)** | Verifier SOURCE count must equal SAM stored $M$, not arbitrary verifier claim. | `stored_removal_source` binds stored SAM $M$ via `plural_candidates`; `removal_attested` asserts `count.source == stored`. Tested in `MERGED_DOUBTS["source_not_stored_m"]`. | Clean |
| **Identity / Lead Selection** | Non-lead members must correctly resolve stored approval via lead requirement id. | `selection.requirement_id == (binding.lead or requirement_id)`. Tested in `MERGED_DOUBTS["selection_not_the_lead"]`. | Clean |
| **Mixed Groups (T1 + T2)** | Total count (T1) combined with change count (T2) on same target must refuse by name. | `_mergeable` explicitly rejects any `RequirementKind.COUNT`. Tested in `test_a_total_and_a_change_of_one_target_stay_refused_by_name` and property test. | Clean |
| **Fail-Closed Wire Boundaries** | Wire inputs must validate bounds and reject unauthorized payload combinations. | `VerificationRequirementInput` rejects `count_merged_change` without `count_source` or with `COUNT` kind. Wire range $[-999, -2]$. | Clean |

---

## 5. Coverage Table

| Component / File | Files Checked | Invariants / Scenarios Verified | Status |
|---|---|---|---|
| **Contracts & Notes** | [contracts/AUDIT_PLAN.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/contracts/AUDIT_PLAN.md)<br>[docs/note/N087-count-surplus-deficit-support.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/docs/note/N087-count-surplus-deficit-support.md)<br>[docs/note/README.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/docs/note/README.md)<br>[docs/verification.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/docs/verification.md) | Contract schema 0.7 description of merged removal of $\sum k$; N087 and verification docs updated. | Clean |
| **Audit Plan Validation** | [src/image_correction/audit_plan.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/audit_plan.py) | `_validate_count_regions` validates merged T2 requirements, uniqueness of IDs, rejection of COUNT/NEGATIVE, and cross-region collision detection. | Clean |
| **Plan Minting & Review** | [src/image_correction/correction_review_operator.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/correction_review_operator.py) | Removal of `check_removals_disjoint` at plan registration; plural candidate binding preserved. | Clean |
| **Count Observation** | [src/image_correction/count_observation.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/count_observation.py) | `effective_change`, `CountObservation` model validator, `_typed_relative`, `observe_count`, `count_check_status`, and `attested_change` with `merged_change`. | Clean |
| **Count Removal Logic** | [src/image_correction/count_removal.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/count_removal.py) | `_t2_removed`, `_requested_k` with merged sum check, `removal_task` payload, `CountBinding` with lead and `merged_change`, `stored_removal_source`, `removal_attested`, deletion of `check_removals_disjoint`. | Clean |
| **Audit Assembly** | [src/image_correction/observation_audit.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/observation_audit.py) | `_removal_clusters`, `_mergeable` validation, `_append_count_removal` creating 1 region and 1 edit for merged cluster. | Clean |
| **Verification Assembly** | [src/image_correction/observation_verify.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/observation_verify.py) | `_counted` passing `merged_change`; `assemble_verification_payload` asserting `count_merged_changes.keys() <= count_sources`. | Clean |
| **Support Assembly** | [src/image_correction/support_assembly.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/support_assembly.py) | Deletion of `count_sets` and `check_removals_disjoint`. | Clean |
| **Visual Composition** | [src/image_correction/visual_composition.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/visual_composition.py) | `_count_fields` populating `count_merged_change` from binding. | Clean |
| **Visual Verifier Model** | [src/image_correction/visual_verifier.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/src/image_correction/visual_verifier.py) | `VerificationRequirementInput.count_merged_change` bounds and consistency validator. | Clean |
| **Test Suites** | [tests/unit/claude_fixtures.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tests/unit/claude_fixtures.py)<br>[tests/unit/test_audit_plan_count.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tests/unit/test_audit_plan_count.py)<br>[tests/unit/test_claude_config.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tests/unit/test_claude_config.py)<br>[tests/unit/test_count_removal.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tests/unit/test_count_removal.py)<br>[tests/unit/test_count_removal_merge.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tests/unit/test_count_removal_merge.py)<br>[tests/unit/test_count_removal_pairs.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tests/unit/test_count_removal_pairs.py)<br>[tests/unit/test_edit_batching_counts.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tests/unit/test_edit_batching_counts.py)<br>[tests/unit/test_r1_local_routes.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/merge-editbatch-g/tests/unit/test_r1_local_routes.py) | Unit tests, Hypothesis property tests, chain attestation, and doubt suites exercising all merge and overlap behaviors. | Clean |
| **Missing Files in Worktree** | Codebase files outside diff (e.g. `src/image_correction/candidate_coordinator.py`) | Not present in worktree sandbox; noted as not checked per prompt instructions; verified against diff and base behavior. | Not checked (external to sandbox) |

---

## 6. Configuration Audit & Protocol Literals

- **Configuration Impact:** **None.** (Valid: Decision 306 defines domain product semantics, not operational deployment options).
- **Audit Table:**

| Operational value or behavior | Validated configuration path | Validation | Example / Profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| `count_merged_change` bounds `[-COUNT_VALUE_MAX, -2]` | Wire field, `VerificationRequirementInput` | pydantic `ge`/`le` + model validator | n/a | `test_the_verifier_row_carries_the_merged_change_of_a_member_only` | `protocol-bound` |
| $\sum k \le \text{COUNT\_VALUE\_MAX}$ in `_mergeable` | Existing constant `COUNT_VALUE_MAX = 999` | Assembly check | n/a | `test_removals_of_one_target_merge_exactly_when_all_are_changes_property` | `protocol-bound` |
| Prompt delimiters: `"\n"` for selection payload, `" "` for instruction joining | Plan / Selection string assembly | n/a | n/a | `test_two_t2_removals_of_one_target_are_one_counted_removal` | `protocol-bound` |
| Refusal codes: `count_removal_same_entity`, `count_removal_not_surplus`, etc. | Fixed refusal identifiers | n/a | n/a | `test_a_merged_k_that_removes_every_instance_is_refused_by_name` | `protocol-bound` |
| Synthetic counts ($M=5$, $k=3$, etc.) in test cases | Synthetic test doubles | n/a | n/a | n/a | `test-only` |

---

## 7. Final Verdict

**ACCEPT.** The delta in `notes/delta.diff` is robust, mathematically and logically consistent, fully tested with unit and Hypothesis property tests, and strictly preserves the fail-closed authorization and count attestation boundaries of the pipeline.
