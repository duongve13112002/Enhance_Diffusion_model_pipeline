> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Code Review: R3-COUNT-REMOVE (Attempt 1)

**Reviewer:** Independent Reviewer (Cross-Family Agent)  
**Task:** Automatic removal of surplus counted objects (decision 295 F2, 298d, 299d; R-050, R-073, R-195, R-218, R-246, R-248)  
**Base Commit:** `65e41963`  
**Verdict:** **RETURN**

---

## 1. Executive Summary & Verdict

The change implements automatic REMOVE-k of surplus counted objects under schema 0.7 (`RegionSelection.COUNT`), with SAM 3 instance retrieval, VLM k-subset selection (`COUNT_REMOVAL_SELECT_V01`), cryptographic binding of approved instances, mask digests, request digest and requirement ID, undilated native-mask assembly, and fail-closed gate routing to G29.

However, the change **MUST BE RETURNED** due to a blocking P1 authorization and data-loss defect (mixed-edit mask union widening) and a P2 user requirement narrowing:

1. **[P1 - Blocking / Data Loss] Mixed-Edit Mask Union Widening:** `_validate_count_regions` (`audit_plan.py:338-375`) and `assemble_audit_plan` (`observation_audit.py:729-788`) only ensure that the count region is the sole region of *its own* edit, but do **not** constrain the plan to carry only that single edit (`len(plan.edits) == 1`). If a prompt contains both a counted surplus and an unrelated violated requirement (e.g., an ATTRIBUTE or GLOBAL modification), both edits are emitted and pass validation. In `support_assembly.py:1800-1815`, all edits in `plan.edits` share a **single** inpainting `native_mask` (`effective_union = combine_masks(...)`). The inpainting backend receives a merged mask covering both the surplus instances and the unrelated modification target with combined instructions, destroying outside-region integrity and kept instances. (Contrast with relation envelopes in `support_assembly.py:1259`, which strictly enforce `len(plan.edits) == 1`).
2. **[P2 - Scope / User Decision 299d Narrowing] Edit-Flow (T2) Closed English-Only Allowlist:** User decision 299d explicitly instructed "đa dạng ngôn ngữ nha" (diverse languages). While T1 (COUNT requirement) is designed to benefit from multilingual numeral readers, T2 edit-flow removal ("remove one of the cups") hardcodes `_REMOVAL_VERBS` to 6 English verb phrases in `count_removal.py:1068-1076`. Any non-English edit request (e.g., Vietnamese "xóa một con mèo", German "entferne eine Tasse") fails closed with `count_removal_count_untyped`. While fail-closed execution is safe, hardcoding English verbs narrows user decision 299d and was logged only as a PM decision pending review.
3. **[P3 - Non-blocking] Missing Tracked Regression Tests for Residual Invariant Branches:** In `tasks/R3_COUNT_REMOVE_TASK.md:2280, 2333`, the implementer noted that the negative-requirement check in `_validate_count_regions` and the placement-job G29 gate in `register_automatic_plan` have no tracked tests.

---

## 2. Findings Table

| ID | Severity | File:Line | Class | Title / Summary | Proof Type |
|---|---|---|---|---|---|
| **F-01** | **P1** | [audit_plan.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/src/image_correction/audit_plan.py#L338-L375)<br>[observation_audit.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/src/image_correction/observation_audit.py#L729-L788)<br>[support_assembly.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/src/image_correction/support_assembly.py#L1800-L1815) | Authorization / Data Loss | Mixed-edit plans allow count removal to share inpaint `native_mask` with unrelated edits, widening edit boundary | `reasoned` (full path) |
| **F-02** | **P2** | [count_removal.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/src/image_correction/count_removal.py#L1068-L1076)<br>[count_removal.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/src/image_correction/count_removal.py#L1170-L1187) | Requirement Narrowing | T2 edit-flow removal grammar hardcodes English verbs only, narrowing user decision 299d | `reasoned` (full path) |
| **F-03** | **P3** | [test_audit_plan_count.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/tests/unit/test_audit_plan_count.py#L1)<br>[test_count_removal_support.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/tests/unit/test_count_removal_support.py#L1) | Test Coverage | Missing tracked tests for negative-requirement refusal in `_validate_count_regions` and placement-job G29 gate | `reasoned` (code inspection) |

---

## 3. Detailed Finding Descriptions

### Finding F-01: Mixed-Edit Plans Permit Count Removal to Share Native Inpaint Mask with Unrelated Edits (P1)

- **Severity:** P1 (Wrong Authorization / Data-Loss Risk; Blocks Attempt 1)
- **Location:**
  - [`src/image_correction/audit_plan.py:338-375`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/src/image_correction/audit_plan.py#L338-L375) (`_validate_count_regions`)
  - [`src/image_correction/observation_audit.py:729-788`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/src/image_correction/observation_audit.py#L729-L788) (`assemble_audit_plan`)
  - [`src/image_correction/support_assembly.py:1800-1815`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/src/image_correction/support_assembly.py#L1800-L1815) (`assemble_correction_pipeline_input`)
- **Exact Input / Execution Path:**
  1. Ledger contains multiple violated requirements:
     - Requirement `q0`: COUNT item "two cups" (surplus: 3 visible in SOURCE, 1 to remove).
     - Requirement `q1`: ATTRIBUTE item "the table is wooden" (currently metal in SOURCE).
  2. `assemble_audit_plan` evaluates `counted = [0]`. The check `if len(counted) > 1 or (counted and accepted):` only checks `accepted` (placement decisions). Because `q1` is an attribute edit (`accepted` is empty), the check does **not** route the plan to `Recommendation.REVIEW`.
  3. `assemble_audit_plan` appends both:
     - `region_count_0` and `edit_requirement_0` (operation: `REMOVE`, selection: `count`)
     - `region_target_1` and `edit_requirement_1` (operation: `ATTRIBUTE`, selection: `one`)
  4. The assembled plan is validated by `_validate_count_regions`. In `_validate_count_regions`:
     ```python
     owners = [edit for edit in plan.edits if region.id in edit.region_ids]
     if len(owners) != 1:
         raise ValueError("a count selection belongs to exactly one edit")
     edit = owners[0]
     if edit.operation is not EditOperationKind.REMOVE or edit.region_ids != (region.id,):
         raise ValueError(...)
     ```
     This check validates that `region_count_0` belongs only to `edit_requirement_0`. It does **not** check `len(plan.edits) == 1` or `len(plan.regions) == 1`.
  5. The plan validates as a valid schema `0.7` `AuditPlan`.
  6. In `support_assembly.py:1800-1815`:
     ```python
     effective_region_ids = _effective_region_ids(plan)
     union = combine_masks(
         (*(region_masks[region_id].png for region_id in effective_region_ids),),
         width=source.descriptor.size.width,
         height=source.descriptor.size.height,
     )
     ```
     `effective_region_ids` contains both `region_count_0` and `region_target_1`.
     `union` combines the k approved removal masks **and** the table mask.
  7. A single `native_mask` spanning both the removed cups and the table is passed to the inpainting backend with concatenated instructions.
- **Observed vs Expected:**
  - *Observed:* The count-removal edit executes concurrently within a single shared native mask containing unrelated modification regions.
  - *Expected:* Brief Design Requirement 3 states: *"Edit: one masked removal with the union mask, under a truthful capability"*. Per pre-mortem item 4.1 and the pattern in `support_assembly.py:1259` (`"the editor binds one native mask to every edit, so an unrelated edit would share the envelope. v1 refuses a mixed job instead"`), a count-removal edit must execute in total isolation. An automatic count-removal plan must not be combined with any other edit.
- **Impact:** Inpainting backends (SDXL / FLUX) repaint the entire native mask according to the combined text instructions. Kept instances and surrounding background adjacent to unrelated edit regions are exposed to unapproved modifications, causing data loss and boundary widening.
- **Minimal Fix:**
  1. In [`src/image_correction/audit_plan.py:338-375`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/src/image_correction/audit_plan.py#L338-L375) (`_validate_count_regions`), enforce single-edit and single-region plan isolation:
     ```python
     if len(plan.edits) != 1 or len(plan.regions) != 1:
         raise ValueError("a count-removal plan carries exactly one edit and one region")
     ```
  2. In [`src/image_correction/observation_audit.py:730`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/src/image_correction/observation_audit.py#L730) (`assemble_audit_plan`), route any multi-violation plan containing a counted removal to `Recommendation.REVIEW`:
     ```python
     if len(counted) > 1 or (counted and (accepted or len(violated) > 1)):
     ```
  3. In [`src/image_correction/support_assembly.py:708-715`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/src/image_correction/support_assembly.py#L708-L715) (`_preflight`), add defense-in-depth:
     ```python
     if any(item.selection is RegionSelection.COUNT for item in plan.regions) and len(plan.edits) != 1:
         return _SupportFailure(SupportStatus.UNSUPPORTED, "count_removal_mixed_edit")
     ```
- **Proof:** `reasoned` with full architectural tracing through `assemble_audit_plan`, `_validate_count_regions`, and `support_assembly.py`.

---

### Finding F-02: Edit-Flow (T2) Removal Grammar Hardcodes English Verbs Only, Narrowing Decision 299d (P2)

- **Severity:** P2 (User Requirement Narrowing)
- **Location:** [`src/image_correction/count_removal.py:1068-1076, 1170-1187`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/src/image_correction/count_removal.py#L1068-L1076)
- **Exact Input / Execution Path:**
  User prompt in Vietnamese: *"Xóa một trong những cái cốc"* (Remove one of the cups).
  `_removal_phrase(text, "cốc")`:
  ```python
  words = unicodedata.normalize("NFKC", text).casefold().rstrip(".!").split()
  # words[0] == "xóa", which is not in _REMOVAL_VERBS ("remove", "delete", "erase", "take away", "take out", "get rid of")
  ```
  `_removal_phrase` evaluates to `False`. `_requested_k` raises `CountRemovalError("count_removal_count_untyped")`.
- **Observed vs Expected:**
  - *Observed:* Non-English edit directives in T2 fail closed with `count_removal_count_untyped`, ending at G29 without removal.
  - *Expected:* User decision 299d mandated: *"Nói chung đa dạng ngôn ngữ nha"* (Generally diverse languages). Decision 282d established that automatic correction must support multiple languages (including Vietnamese). While T1 benefits from multilingual numeral parsing via `attested_total` (in R3-COUNT-READING), T2 restricts removal verbs to a closed English tuple (`_REMOVAL_VERBS`).
- **Impact:** System fails to provide automatic counted removal for any non-English prompt phrasing in the edit flow. Although fail-closed behavior safely prevents wrongful deletion, it constitutes a functional narrowing of user decision 299d.
- **Minimal Fix:**
  Expand `_REMOVAL_VERBS` to include standard multilingual removal verbs (e.g., Vietnamese: `"xóa"`, `"bỏ"`, `"bớt"`, `"loại"`, `"lấy" "ra"`; French: `"supprimer"`, `"retirer"`, `"enlever"`; German: `"entfernen"`, `"löschen"`), or keep T2 as an explicit documented residual and request user approval to defer full multilingual T2 extraction to the VLM-based planner.
- **Proof:** `reasoned` via code inspection of `_REMOVAL_VERBS` and user decisions 299d / 282d.

---

### Finding F-03: Missing Tracked Tests for Invariant Defensive Branches (P3)

- **Severity:** P3 (Test Coverage Gap; Non-blocking)
- **Location:**
  - [`tests/unit/test_audit_plan_count.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/tests/unit/test_audit_plan_count.py)
  - [`tests/unit/test_count_removal_support.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countremove-rev-g/tests/unit/test_count_removal_support.py)
- **Exact Path:**
  1. `_validate_count_regions` in `audit_plan.py:372-374`:
     ```python
     if len(edit.requirement_ids) != 1 or (
         requirement_by_id[edit.requirement_ids[0]].kind is RequirementKind.NEGATIVE
     ):
         raise ValueError("a count removal addresses exactly one non-negative requirement")
     ```
     No tracked test exercises the case where `requirement_by_id[...]` has `kind == RequirementKind.NEGATIVE`.
  2. `register_automatic_plan` in `correction_review_operator.py:1578`:
     ```python
     if counted and (placement_job or ...):
         raise AutomaticRefusal("G29", AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE)
     ```
     No tracked test exercises `placement_job == True` triggering G29 for a count region.
- **Observed vs Expected:**
  - *Observed:* Implementer documented both as unexercised residuals in `tasks/R3_COUNT_REMOVE_TASK.md:2280, 2333`.
  - *Expected:* Rule 7 and Decision 130 require fail-closed allowlist branches to be verified with explicit tracked regression tests.
- **Impact:** Regression vulnerability if validation logic is refactored in future tasks.
- **Minimal Fix:** Add unit tests in `test_audit_plan_count.py` for a negative requirement bound to a count edit, and in `test_count_removal_support.py` for an automatic placement job attempting count removal.
- **Proof:** Code inspection and implementer's self-reported test gaps in `tasks/R3_COUNT_REMOVE_TASK.md`.

---

## 4. Coverage Table (Including Clean Dimensions)

| Dimension | Status | Notes & Verification Evidence |
|---|---|---|
| **Subset Selection & Cardinality Binding** | **CLEAN** | Strict enforcement of $|K| == k$ in `_SelectionWire`, `parse_selection`, `CountSelectionApproval.bound_selection`, and `PluralCandidateApproval.unique_ids`. Proper subset verified by `set(count_selection.selected_candidate_ids) < set(candidate_ids)`. Property test `test_approval_is_exactly_k_and_edits_nothing_outside_property` proves no extra candidates are chosen. |
| **Mask & Request Digest Invariance** | **CLEAN** | Approval binds `request_sha256` (canonical JSON over payload, labels, candidate IDs, mask digests), `selected_mask_sha256s`, and `union_mask_sha256`. Support assembly re-derives `task` and `binding` on frozen SAM response and checks exact equality (`test_a_tampered_selection_never_edits`). |
| **Kept Instance Protection & Spatial Overlap** | **CLEAN** | `bind_selection` explicitly checks `masks_overlap(union.png, masks[item])` against every kept instance ID. Any shared pixel raises `count_removal_kept_instance_overlap` and fails closed at G29. Verified by `test_overlap_with_kept_instance_refuses`. |
| **Mask Transport & Dilation Restrictions** | **CLEAN** | `_preflight` strictly forbids dilation (`strategy.mask_dilation_px != 0` -> `count_removal_dilation_forbidden`) and requires `MaskTransport.NATIVE_MASK` (`count_removal_mask_unsupported`). Verified by `test_a_route_without_a_native_mask_refuses_by_name` and `test_a_dilated_composite_mask_refuses`. |
| **Trigger Strictness (Non-exact / Untyped / Lenient)** | **CLEAN** | T1 requires `attested_total`, `CountBound.EXACT`, and `observe_count` surplus direction with delta matching $k$. Lenient ("at least", "two or three") and relative counts fail closed with `count_removal_count_untyped`. T2 rejects total-stating phrases ("keep 1", "make it 5") via `trusted_count is not None` checks. |
| **Fallback Route Route Isolation** | **CLEAN** | Fallback routes cannot change $k$ because $k$ is immutable in `plan.regions[0].selection_count`. If a fallback route lacks native mask support, preflight fails and authorization loop breaks, preventing unauthorized fallback execution. |
| **Deadlines & Resource Budgets** | **CLEAN** | Selection timeout is dynamically bounded by `min(limits.request_timeout_seconds, deadline_seconds / (1 + repairs))`. Expired deadline returns `count_removal_deadline_exceeded` with zero VLM calls spent (`test_selection_deadline_refuses`). Maximum schema repairs strictly bounded to $0..1$. |
| **Raw Artifacts & Response Isolation** | **CLEAN** | Raw selection replies are persisted under `vlm/count-removal-<uuid4>/` with validated regex `_NAMESPACE`. `test_service_selection_spends_one_bounded_call_and_keeps_the_reply` proves storage. |
| **Model-Facing Schema & Backward Compatibility** | **CLEAN** | `AuditPlan.model_json_schema()` strips `count`, `selection_count`, and `0.7`, keeping model-facing audit schemas byte-identical to `0.5`. Pre-0.7 plans exclude `selection_count` from dumps, preserving canonical bytes and digests (`test_a_pre_07_plan_keeps_its_canonical_bytes`). |
| **Audit Context Permission Flag Omission** | **CLEAN** | Omission of `context.count_removal_permitted` (unlike `editor_placed`) was reviewed. Because an executable `AuditPlan` grants zero execution authority by itself, and human review, registry loading, automatic authorizer, and support assembly all fail closed unless `automatic_count_removal.enabled` is True, execution is safe against unauthorized widening. |
| **Configuration Audit & Profile Golden Digests** | **CLEAN** | `AutomaticCountRemovalSettings` is fully validated (StrictBool, bounded StrictFloat timeout, StrictInt repairs). All 7 automatic profiles explicitly declare settings. All 5 profile golden digests in `test_auto_reference_off_golden.py` re-pinned correctly. |
| **Hash-Scope Manifest Consistency** | **CLEAN** | `count_removal.py` added to all four implementation manifests: `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, and `qwen21_qualification.py`. |
| **Targeted Mutation Testing** | **CLEAN** | 10 mutants (M1-M10) evaluated across T2 parsing, hint route admission, digest validation, whole-set selection, mint switch, and kept overlap; all 10 killed by focused unit tests. |

---

## 5. Review Verdict & Recommendations

### Verdict: **RETURN**

The code is well-structured, thoroughly typed, and includes rigorous property and unit tests for the core selection and binding mechanics. However, **Finding F-01 (P1)** constitutes an authorization widening and data-loss risk where multi-edit plans merge removal and modification operations into a single inpainting mask.

### Actions Required for Attempt 2:
1. **Fix F-01:**
   - In `_validate_count_regions`, assert that any schema 0.7 count-removal plan carries exactly one edit and one region (`len(plan.edits) == 1 and len(plan.regions) == 1`).
   - In `assemble_audit_plan`, ensure that if `counted` is non-empty, any other violated requirement (whether placement, attribute, or global) routes the plan to `Recommendation.REVIEW`.
   - In `support_assembly.py:_preflight`, fail closed with `count_removal_mixed_edit` if a count region co-exists with multiple edits.
2. **Address F-02:**
   - Either extend `_REMOVAL_VERBS` in `count_removal.py` to support core multilingual verbs (Vietnamese, etc.) per decision 299d, or formally log a PM decision and confirm with user whether T2 edit-flow multilingual support is deferred to the VLM-based planner.
3. **Resolve F-03:**
   - Add unit tests for the negative-requirement validation branch in `test_audit_plan_count.py` and the placement-job G29 gate in `test_count_removal_support.py`.
