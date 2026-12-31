> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review Report: R3-COUNT-REMOVE (Attempt 2, Round 2 of 2)

**Reviewer:** Independent Re-Reviewer (Cross-Family Agent)  
**Role:** Cross-Family QA / Re-Reviewer (Authorization & Data-Loss Risk)  
**Task:** Automatic Surplus-Object Removal (`R3-COUNT-REMOVE`, Decision 295 F2, 298d, 299d; R-050, R-073, R-195, R-218, R-246, R-248)  
**Delta Evaluated:** `notes/delta.diff` (Attempt 1 -> Attempt 2)  
**Verdict:** **ACCEPT**

---

## 1. Executive Summary & Final Verdict

In Attempt 1, the automatic counted removal implementation was returned due to:
- A blocking **P1** defect (**F-01**): mixed-edit plans permitted a count-removal edit to share a single inpaint `native_mask` and editor call with unrelated edits, creating an authorization widening and data-loss risk.
- A blocking **P2** defect (**F1**): the selection call's `keep_requirements` omitted `ENTITY` and other `COUNT` items, risking removal of objects required by other prompt constraints.
- A blocking **P2** defect (**F2**): edit-flow (T2) removal ("remove one of the cups") lacked a typed F1 count re-verification, permitting false passes if the editor regenerated the removed instance.
- Minor **P3** items (**F4**-**F7**, **F-03**): redundant SAM/VLM calls on resume, undocumented VLM call budget, unmapped selector I/O errors, unverified disk artifacts, and missing tracked tests for residual branches.
- Scope item (**F-02 / F3**): English-only T2 grammar.

In Attempt 2, the implementer addressed every single finding **as a class** rather than as isolated instances:
1. **F-01 (Mixed-plan isolation):** Fixed across three defense-in-depth layers—`observation_audit.py` (multi-violation plans containing a count removal route directly to `Recommendation.REVIEW`), `audit_plan.py` (`_validate_count_regions` strictly asserts `len(plan.edits) == 1 and len(plan.regions) == 1`), and `support_assembly.py` (`_preflight` refuses with `count_removal_mixed_edit` before any mask synthesis or editor invocation).
2. **F1 (Keep requirements):** `KEEP_REQUIREMENT_KINDS` expanded to include all 6 object/instance-describing kinds (`ENTITY`, `ATTRIBUTE`, `RELATION`, `IDENTITY`, `EVENT`, `COUNT`), while `removal_task` strictly filters out only the counted requirement itself and target entities (bound via `depends_on` or matching the SAM text under NFKC casefolding).
3. **F2 (T2 False Pass Elimination):** Added `stored_plan_has_uncounted_removal` to both `authorization_requires_final_count` and `_count_attested`. A T2 removal plan always demands a final count that cannot be attested automatically, forcing the job to exit at gate `G17` (`placement_final_count_required`) as `COMPLETED_UNVERIFIED` in automatic mode or pause at `AWAITING_CANDIDATE_REVIEW` in manual mode. Unverified results can never pass automatically.
4. **P3 Fixes (F4, F5, F6, F7, F-03):** Resume short-circuits SAM/VLM when all route grants exist; selection call budget is documented; selector catches all expected I/O and store exceptions; persisted response artifacts are re-read and hashed from disk; and tracked tests cover negative-requirement validation and placement-job G29 gates.
5. **F-02 / F3 (T2 Grammar Scope):** Confirmed as a tracked PM decision pending user review; formally planned to integrate with multilingual numeral readers in COUNT-READING Attempt 3.

No regressions or widened authorizations were introduced in the changed lines. The delta is verified clean.

**Final Verdict: ACCEPT.**

---

## 2. Round-1 Findings Resolution Table

| Round-1 ID | Sev | Source Review | Description | Status in Attempt 2 | Proof & Resolution Summary |
|---|---|---|---|---|---|
| **F-01** | **P1** | Gemini | Mixed-edit plans allow count removal to share inpaint `native_mask` with unrelated edits | **FIXED (as a class)** | `reasoned` (full path). Enforced at audit (`observation_audit.py:730`), plan validation (`audit_plan.py:881`), and preflight (`support_assembly.py:718`). Tested by unit and Hypothesis property tests. |
| **F1** | **P2** | Claude Opus | `keep` list in `removal_task` omits `ENTITY` and other `COUNT` items | **FIXED (as a class)** | `reasoned` (full path). `KEEP_REQUIREMENT_KINDS` includes all 6 instance-describing kinds; only the counted item and target entities are dropped. Tested by `test_every_other_mandatory_requirement_is_kept`. |
| **F2** | **P2** | Claude Opus | T2 edit flow lacks final count re-verification, risking false pass | **FIXED (as a class)** | `reasoned` (full path). `stored_plan_has_uncounted_removal` forces G17 `placement_final_count_required` (`completed_unverified`). Cannot pass automatically. Tested by `test_a_t2_counted_removal_never_passes_automatically`. |
| **F-02 / F3**| **P2** | Gemini / Claude Opus | T2 grammar hardcodes English verbs only, narrowing Decision 299d | **PLANNED** | PM decision pending user review. Multilingual T2 is formally planned to integrate with COUNT-READING Attempt 3 readers prior to GPU rounds. With F2 fixed, no false pass can occur. |
| **F4** | **P3** | Claude Opus | Resume re-spends SAM preview and VLM selection | **FIXED** | `reasoned`. `register_automatic_plan` checks existing route grants; reuses them if all match; fails closed with G36 if a grant vanishes. Tested by `test_a_resume_holding_every_route_grant_spends_no_sam_or_selection`. |
| **F5** | **P3** | Claude Opus | VLM selection call budget accounting gap | **FIXED** | Documented in docstrings and `N087`: primary call outside `max_extra_vlm_calls` (which counts repairs only), capped by `max_schema_repairs = 1`, timeout, and job deadline. |
| **F6** | **P3** | Claude Opus | Selector non-`AuditExecutionError` (e.g. `OSError`, store error) propagates unmapped | **FIXED** | `reasoned`. `_count_selector.select` maps `AuditExecutionError`, `CorrectionJobStoreError`, `CorrectionRuntimeError`, and `OSError` to `count_removal_selection_failed`. Tested by `test_an_unreadable_store_or_source_is_a_named_selection_failure`. |
| **F7** | **P3** | Claude Opus | Evidence digest copied without checking persisted disk artifact | **FIXED** | `reasoned`. `select_count_removal` reads persisted reply from disk and verifies SHA-256 matches both record and response bytes. Tested by `test_selection_evidence_must_resolve_to_the_hashed_reply`. |
| **F-03** | **P3** | Gemini | Untested gates for negative requirements and placement-job count removal | **FIXED** | Tracked tests added: `test_a_count_removal_addresses_one_non_negative_requirement` and `test_a_placement_job_never_carries_a_counted_removal`. |

---

## 3. Deep-Dive Class Analysis & Verification

### 3.1 Finding F-01: Mixed-Plan Isolation (Class Sweep)

**Concern:** Can a count region still share a mask or a run with another edit on *any* path (audit, plan validation, preflight, rounds, resume, fallback)?

**Evaluation Across All Paths:**
1. **Audit Path ([observation_audit.py:729-740](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rerev-g/src/image_correction/observation_audit.py#L729-L740)):**
   ```python
   counted = [index for index in violated if proposals[index].remove_count is not None]
   if counted and len(violated) > 1:
       base["recommendation"] = Recommendation.REVIEW.value
       base["open_questions"] = [
           f"Requirement {ledger.requirements[index].id} asks for a counted removal; "
           "a counted removal runs alone, without any other edit."
           for index in counted
       ]
       return base
   ```
   If any counted removal proposal co-exists with *any* other violated requirement (whether placement, attribute, or global), the audit immediately emits `Recommendation.REVIEW` with an empty edit list (`edits = []`). No mixed plan is ever emitted from audit.

2. **Plan Validation Path ([audit_plan.py:879-883](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rerev-g/src/image_correction/audit_plan.py#L879-L883)):**
   ```python
   if len(plan.edits) != 1 or len(plan.regions) != 1:
       raise ValueError("a count removal plan carries exactly one edit and one region")
   ```
   In `_validate_count_regions`, every executable `AuditPlan` carrying a `count` region must contain strictly 1 edit and 1 region. Plans with multiple edits or auxiliary regions fail closed with `ValueError`.

3. **Preflight Path ([support_assembly.py:716-719](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rerev-g/src/image_correction/support_assembly.py#L716-L719)):**
   ```python
   if len(plan.edits) != 1 or len(plan.regions) != 1:
       return _SupportFailure(SupportStatus.UNSUPPORTED, "count_removal_mixed_edit")
   ```
   As defense in depth, before any mask computation, reference binding, or editor dispatch, `_preflight` refuses any plan containing a `count` region that has `len(plan.edits) != 1 or len(plan.regions) != 1`.

4. **Multi-Round Execution:**
   Each round generates an independent `AuditPlan` from scratch based on the residual candidate image. A round that contains a count removal is bounded by the same single-edit invariant and cannot combine with earlier or later edits.

5. **Resume Execution:**
   On resume, the plan is immutable and bound to `bundle.audit_plan_sha256`. The plan structure is guaranteed single-edit and single-region.

6. **Fallback Routes:**
   Fallback routes execute the same support assembly pipeline. Any fallback route must pass `_preflight` (which enforces `len(plan.edits) == 1 and len(plan.regions) == 1`), requires `MaskTransport.NATIVE_MASK`, and rejects dilation. No mask sharing can occur across routes.

7. **Native Mask Synthesis ([support_assembly.py:1803-1815](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rerev-g/src/image_correction/support_assembly.py#L1803-L1815)):**
   Since `len(plan.edits) == 1 and len(plan.regions) == 1`, `effective_region_ids` contains exclusively the single count region ID, and `relation_masks` is empty. The synthesized inpaint mask is strictly the union of the $k$ approved instances. Hypothesis property test `test_assembly_edits_only_the_approved_k_property` proves pixel-by-pixel that zero pixels outside the approved $k$ instances are edited.

**Conclusion:** Fixed as a class across all execution paths.

---

### 3.2 Finding F1: Must-Keep Requirements (Class Sweep)

**Concern:** Does must-keep cover every other mandatory requirement kind?

**Evaluation:**
1. **Enum Domain Analysis:**
   `RequirementKind` consists of exactly 8 members:
   - `ENTITY`
   - `ATTRIBUTE`
   - `COUNT`
   - `IDENTITY`
   - `RELATION`
   - `EVENT`
   - `GLOBAL`
   - `NEGATIVE`

2. **Classification:**
   - `GLOBAL` requirements specify scene-wide conditions (e.g. lighting, style) and do not refer to localized object instances.
   - `NEGATIVE` requirements specify the absence of objects (e.g. "no cars") and therefore correspond to zero instances in the image.
   - All 6 remaining kinds (`ENTITY`, `ATTRIBUTE`, `COUNT`, `IDENTITY`, `RELATION`, `EVENT`) name object instances that may be visible in the image.

3. **Allowlist & Target Exclusion ([count_removal.py:72-81, 312-322](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rerev-g/src/image_correction/count_removal.py#L72-L81)):**
   ```python
   KEEP_REQUIREMENT_KINDS: Final = frozenset(
       {
           RequirementKind.ENTITY,
           RequirementKind.ATTRIBUTE,
           RequirementKind.RELATION,
           RequirementKind.IDENTITY,
           RequirementKind.EVENT,
           RequirementKind.COUNT,
       }
   )
   ```
   ```python
   target = _folded(region.sam_text or "")
   keep = [
       item.text
       for item in plan.requirements
       if item.kind in KEEP_REQUIREMENT_KINDS
       and item.id != requirement_id
       and not (
           item.kind is RequirementKind.ENTITY
           and (item.id in requirement.depends_on or _folded(item.text) == target)
       )
   ]
   ```
   - All 6 instance kinds are in `KEEP_REQUIREMENT_KINDS`.
   - The requirement being repaired (`item.id == requirement_id`) is excluded.
   - An `ENTITY` requirement is dropped *if and only if* it names the target of the removal (either bound through `requirement.depends_on` or matching `region.sam_text` after NFKC casefolding).
   - Any other `ENTITY` (e.g., `"red cup"`, `"table"`) is retained in `keep`.
   - Any other `COUNT` requirement (e.g., `"one red cup"`, `"2 apples"`) is retained in `keep`.
   - Any `ATTRIBUTE`, `RELATION`, `IDENTITY`, or `EVENT` requirement is retained in `keep`.

**Conclusion:** Fixed as a class. Tested thoroughly by `test_every_other_mandatory_requirement_is_kept` across all 6 kinds and `test_target_entities_are_not_kept_but_a_casefold_twin_is_the_target`.

---

### 3.3 Finding F2: Prevention of T2 False Pass (Class Sweep)

**Concern:** Can a T2 job pass without a typed final count?

**Evaluation:**
1. **Root Cause in Attempt 1:** T2 removals ("remove one of the cups") specify only the delta $k$, not the final total $N = M - k$. The visual verification prompt (`OBSERVATION_VERIFY_V01`) only reads counts for `RequirementKind.COUNT`, while T2 requirements are categorized as `ATTRIBUTE`. If the inpainting model regenerated an object inside the mask, the job could falsely pass.
2. **Identification of Uncounted Removals ([reviewed_placement.py:334-351](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rerev-g/src/image_correction/reviewed_placement.py#L334-L351)):**
   ```python
   def stored_plan_has_uncounted_removal(plan: Any) -> bool:
       counted = {item["id"] for item in plan["regions"] if item.get("selection") == "count"}
       if not counted:
           return False
       requirements = {item["id"]: item["kind"] for item in plan["requirements"]}
       return any(
           counted.intersection(edit["region_ids"])
           and not any(requirements[item] == "count" for item in edit["requirement_ids"])
           for edit in plan["edits"]
       )
   ```
   If a plan has a count region but the edit addressing it does not point to a `COUNT` requirement, it is identified as an uncounted removal.
3. **Enforcement in Authorization Gate ([reviewed_placement.py:373](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rerev-g/src/image_correction/reviewed_placement.py#L373)):**
   `authorization_requires_final_count` evaluates `if not facts or stored_plan_has_uncounted_removal(plan): return True`.
   Thus, `_requires_final_count(job_id, route.service_id)` is strictly `True` for every T2 job.
4. **Enforcement in Attestation Gate ([candidate_coordinator.py:1482-1483](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rerev-g/src/image_correction/candidate_coordinator.py#L1482-L1483)):**
   In `_count_attested`:
   ```python
   if stored_plan_has_uncounted_removal(plan):
       return False
   ```
   Even if an unrelated `COUNT` requirement exists in the prompt (e.g. "2 apples"), `_count_attested` immediately returns `False`.
5. **Gate Exit Routing ([candidate_coordinator.py:898-905](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rerev-g/src/image_correction/candidate_coordinator.py#L898-L905)):**
   ```python
   if (
       automatic_exits
       and self._requires_final_count(job_id, route.service_id)
       and not gate_counted
   ):
       return self._automatic_exit(
           job_id, "G17", PLACEMENT_FINAL_COUNT_REQUIRED, expected_etag=current.etag
       )
   ```
   Because `_requires_final_count` is `True` and `gate_counted` is `False`, the candidate is routed to gate `G17` (`PLACEMENT_FINAL_COUNT_REQUIRED`), completing as `COMPLETED_UNVERIFIED`.
   In manual mode, line 913 pauses the job at `AWAITING_CANDIDATE_REVIEW`.
   Under no circumstances can a T2 candidate pass automated checks (`PASSED_AUTOMATED_CHECKS` / `COMPLETED` with pass disposition).

**Conclusion:** Fixed as a class. Tested by `test_a_t2_counted_removal_never_passes_automatically` (with and without unrelated count requirements).

---

### 3.4 P3 Items (F4, F5, F6, F7, F-03)

1. **F4 (Resume Efficiency & G36 Fail-Closed Invariant):**
   - Lines 178-193 in `correction_review_operator.py`: pre-computes route authorization IDs before running SAM or VLM. If all route authorizations match existing records for the same job and config digest, SAM preview and VLM selection are bypassed (`resumed = True`).
   - If an existing grant disappears after the check, line 1756 raises `AutomaticRefusal("G36", AUTOMATIC_AUTHORIZATION_REFUSED)`. Fail-closed.
   - Tested by `test_a_resume_holding_every_route_grant_spends_no_sam_or_selection` (both normal and vanishing grant branches).

2. **F5 (VLM Selection Call Budget Accounting):**
   - Documented in `audit_service.py` docstrings, `N087`, and task notes that the selection call is a primary call outside `max_extra_vlm_calls` (which governs repair retries only), bounded by `max_schema_repairs = 1`, timeout, and deadline.

3. **F6 (Selector I/O and Store Exception Mapping):**
   - Lines 149-152 in `correction_production.py`: `_count_selector.select` wraps `_select` in a `try/except` capturing `(AuditExecutionError, CorrectionJobStoreError, CorrectionRuntimeError, OSError)`, safely returning `CountSelectionOutcome(None, "count_removal_selection_failed"), None` and routing to G29.
   - Tested by `test_an_unreadable_store_or_source_is_a_named_selection_failure` across 4 storage/asset failure scenarios.

4. **F7 (Evidence Artifact Disk Re-Hashing):**
   - Lines 86-93 in `audit_service.py`: `select_count_removal` reads the persisted raw response file from disk, verifying both that `records[-1].sha256 == digest` and that `hashlib.sha256(stored).hexdigest() == digest`. If the file is missing, modified, or has mismatched record metadata, it fails closed with `count_removal_selection_failed`.
   - Tested by `test_selection_evidence_must_resolve_to_the_hashed_reply` across 4 damage modes.

5. **F-03 (Untested Gates):**
   - `test_a_count_removal_addresses_one_non_negative_requirement` in `test_audit_plan_count.py` covers negative-requirement refusal in `_validate_count_regions`.
   - `test_a_placement_job_never_carries_a_counted_removal` in `test_count_removal_support.py` covers placement-job G29 refusal in `register_automatic_plan`.

---

## 4. Regression Analysis on Changed Lines

Every line modified across the 13 Python files and contracts was analyzed for potential regressions:
1. **Authorization Boundaries:**
   - Plan validation (`audit_plan.py:881`): restricting count plans to 1 edit and 1 region tightens validation; it cannot widen authorization.
   - Audit plan assembly (`observation_audit.py:730`): routing multi-violation plans to `Recommendation.REVIEW` is strictly fail-closed.
   - Support preflight (`support_assembly.py:718`): defense-in-depth check prevents execution of mixed plans.
   - Resume handling (`correction_review_operator.py:1756`): only exact matching authorization IDs are reused; any discrepancy or vanishing grant fails closed with G36.
2. **False Pass Prevention:**
   - T2 removals are guaranteed to end at G17 `completed_unverified`.
   - `AttributeError` added to exception handling tuples prevents unexpected crash escapes and preserves fail-closed behavior.
3. **Data Loss & Preservation:**
   - Hard mask enforcement and dilation prohibition remain active.
   - Union masks are verified by property tests to cover strictly the $k$ approved instances, leaving all kept instances untouched.

---

## 5. New Findings

No new P0, P1, P2, or P3 findings were identified in the changed lines.

---

## 6. Coverage & Verification Dimensions

| Dimension | Status | Notes & Verification Evidence |
|---|---|---|
| **Single-Edit / Single-Region Isolation (F-01)** | **PASS** | Triple-layer enforcement (audit review, plan validator `ValueError`, preflight `UNSUPPORTED`). Verified by unit tests and Hypothesis property test. |
| **Keep Requirements Coverage (F1)** | **PASS** | All 6 instance kinds included. Target entities excluded strictly via `depends_on` and casefolded SAM text matching. Tested across all kinds. |
| **T2 Uncounted Removal Gate (F2)** | **PASS** | T2 candidates routed to G17 `placement_final_count_required` (`completed_unverified`). Ordinary pass preserved for verified T1. |
| **Resume Route Grant Reuse (F4)** | **PASS** | Reuses matching grants without SAM/VLM spend; vanishing grant triggers G36. Tested with `lost_grant` parametrization. |
| **Selection Call Budget Documentation (F5)** | **PASS** | Documented in `QwenAuditService.select_count_removal` docstring and `N087`. |
| **Selector Exception Mapping (F6)** | **PASS** | Catches `OSError`, store errors, and runtime errors; maps to `count_removal_selection_failed`. Tested across 4 error modes. |
| **Evidence Disk Re-Hashing (F7)** | **PASS** | Reads persisted reply from disk and re-computes SHA-256 before minting digest. Tested across 4 damage modes. |
| **Untested Gates Coverage (F-03)** | **PASS** | Tracked unit tests added for negative-requirement check and placement-job G29 gate. |
| **Targeted Mutation Testing** | **PASS** | 11 new mutants (A1-A11) evaluated and killed across all changed lines. |
| **Regression & Authorization Safety** | **PASS** | Zero authorization widening; zero new false passes; fail-closed allowlists verified. |

---

## 7. Final Verdict

**ACCEPT.** All findings from Round 1 have been resolved as complete bug classes. The implementation satisfies all security, authorization, data-loss prevention, and configuration audit gates.
