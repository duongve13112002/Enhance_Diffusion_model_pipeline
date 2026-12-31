> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review: R3-MASKFREE-ROUTES (Attempt 3, Round 2)

**Reviewer:** Independent Re-Reviewer (Other Model Family — Gemini)  
**Role:** Second high-risk reviewer (authorization and concurrency risk)  
**Diff Under Review:** `notes/delta.diff` (Attempts 1-2 `1b9cb7b5` to Attempt 3)  
**Verdict:** **ACCEPT**

---

## 1. Findings Table

| Finding ID | Severity | File:Line | Input / Condition | Observed vs Expected | Impact | Minimal Fix | Verification |
|---|---|---|---|---|---|---|---|
| F1 (Round 1) | P1 (Blocking) | `src/image_correction/config.py`, `deterministic_composite.py`, `candidate_coordinator.py`, `correction_review_operator.py`, `openai_images_correction_route.py` | Dispatch of non-ADD / non-editor-placed jobs when the capacity-one route is ordered | Observed in attempts 1-2: Profile-wide exception allowed non-ADD and reviewed jobs to route to capacity-one FLUX global route. Expected: Decision 300 exception scoped strictly per job to editor-placed ADD jobs only. | Fixed in attempt 3: Capacity-one route is flagged `editor_placed_only`; all other job classes skip it with 0 calls (`capacity_one_route_editor_placed_only`), falling back to mask routes. Executor enforces plan and request region checks. | Verified fixed as a class across all dispatch sites. | Reasoned & verified against `test_capacity_one_per_job.py` |
| F2 (Round 1) | P3 (Non-blocking note) | `tests/unit/test_auto_reference_off_golden.py:131,141` | Git merge with parallel branch `R3-TOKEN-CONFIG` | Observed: Golden pins in dev and H200 match base `65e41963`; git merge will conflict. Expected: PM recomputes both golden SHA-256 digests on merged bytes at integration. | Operational merge requirement; no code defect in attempt 3. | PM recomputes golden digests post-merge. | Reasoned |
| F3 (Round 1) | P3 (Non-blocking note) | `tests/unit/test_capacity_one_per_job.py:302-340` (replaces `test_flux_global_route.py:178-200`) | Hypothesis property testing ordering predicate | Observed in attempts 1-2: Property restated predicate conjunction. Expected: Property runs against real config model and tests full permutation space against an independent oracle. | Fixed in attempt 3: New property tests real `RuntimeSettings.model_validate` across chain permutations, fallback modes, and operator job kinds. | Verified fixed. | Reasoned |
| F4 (Round 1) | P3 (Non-blocking note) | `tests/unit/test_capacity_one_per_job.py:424-462` | Admission timeout end-to-end execution | Observed in attempts 1-2: Raise path at timeout untested end-to-end. Expected: Driven executor test proving typed exception, zero requests sent, and zero slot leaks. | Fixed in attempt 3: `test_an_admission_timeout_is_typed_releases_nothing_it_did_not_hold_and_leaks_no_call` exercises real timeout through mock and verifies gate state. | Verified fixed. | Reasoned |

*(No new P0–P2 blocking findings. All authorization, ordering, and concurrency paths fail closed.)*

---

## 2. Decision 300 & Scope Checks

### 2.1 F1 as a Class (Dispatch Sweep & Job Classes)

We verified every dispatch entry identified in the sweep table to ensure no job class can bypass authorization and execute on the capacity-one route:

1. **Non-ADD jobs (automatic or reviewed REMOVE, REPLACE, ATTRIBUTE, count removal):**
   - In `CandidateCoordinator._run_admitted`: `stored_editor_placed` is `False`. `route_ineligibility` evaluates `editor_placed_only and not editor_placed` and returns `CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY`.
   - The coordinator records a zero-call skip summary with `editor_logical_calls == 0`, `editor_transport_attempts == 0`, and `ineligibility={"refusal": "capacity_one_route_editor_placed_only", "editor_placed": False, "editor_placed_only": True}`.
   - The coordinator advances to ordinal 1 (the native-mask route `flux2-klein-images-edit`), which serves the job without serialization.
   - Tested in `test_capacity_one_per_job.py` across all 7 coordinator job kinds (`COORDINATOR_KINDS`).

2. **Non-editor-placed ADD jobs (automatic or manual box ADD):**
   - Box ADD jobs use `RegionKind.PLACEMENT`, not `RegionKind.EDITOR_PLACED`.
   - `stored_editor_placed` is `False`, so `route_ineligibility` returns `CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY`.
   - If no mask route is available, the coordinator transitions to `FAILED` with `candidate_route_unsupported` (automatic) or `NEEDS_REVIEW` (manual).

3. **F4 placement child jobs:**
   - Under `correction_review_operator._route_window`, a placement job (`placement=True, replan=False`) restricts its window to `window[:1]` (`[flux2-klein-global-images-edit]`).
   - For an F4 child, `editor_placed` is `False`.
   - `_first_eligible_service_id` returns `None`. The operator refuses authorization.
   - In the coordinator, `_eligible_routes` returns `self._routes[:1]`. Route 0 is skipped via `route_ineligibility`. With no remaining routes, the coordinator fails closed (`CANDIDATE_ROUTE_UNSUPPORTED` / G34). Zero calls to the capacity-one route.

4. **Re-planned box ADD jobs (Decision 287a):**
   - When `placement=True, replan=True`, `_route_window` opens the whole chain `(FLUX_GLOBAL, FLUX_NATIVE)`.
   - Route 0 (`FLUX_GLOBAL`) is ineligible because `editor_placed` is `False`.
   - Route 1 (`FLUX_NATIVE`) is eligible and selected. The re-planned box ADD runs exclusively on the mask route.

5. **Resume & Cursor Advance:**
   - Resuming past route 0 (`candidate_index >= 1`) in `CandidateCoordinator` starts at ordinal 1. Route 0 is never evaluated or executed.
   - In the operator, `candidate_index=1` skips route 0 (`current = index >= candidate_index` is False) and returns `FLUX_NATIVE`.
   - `require_current_route_authorization` validates `first_eligible_route_index(job_id, start=candidate_index)`. For a non-editor-placed job, if route 0 was passed, it rejects authorization for route 0 with `CandidateCoordinatorError("authorization does not match the current candidate route")`.

6. **Later Rounds (Edit Rounds):**
   - Multi-round execution inside `run_edit_rounds` repeatedly invokes `edit(request, instruction)`.
   - `OpenAIImagesCorrectionRouteExecutor.edit` explicitly re-checks every request region:
     ```python
     if self._editor_placed_only and any(
         region.support_kind is not RegionSupportKind.EDITOR_PLACED
         for region in request.regions
     ):
         raise CapacityOneRouteRefusalError(self._service_id, "request region")
     ```
   - In addition, `execute()` re-validates the reviewed plan via `_editor_placed_add_plan(plan)`, requiring all regions to be `RegionKind.EDITOR_PLACED` and all edits to be `EditOperationKind.ADD`.

7. **Executor Refusal & Advance Backstop (`_may_advance`):**
   - If an executor encounters a non-ADD plan or non-editor-placed request, it raises `CapacityOneRouteRefusalError`.
   - `_may_advance` checks whether the refusal can advance. `editor_error:capacity_one_route_editor_placed_only` is NOT in the allowed advance set, so `_may_advance` returns `False`. The coordinator immediately halts the job with `FAILED` without advancing to subsequent routes.

### 2.2 Implementer Decision & Decision 300

The implementer ordered `[flux2-klein-global-images-edit, flux2-klein-images-edit]` with `flux2-klein-global-images-edit` first in the chain, requiring non-ADD jobs to skip it with zero calls.

- **Honouring Decision 300:**
  - Decision 300 states: *"The dev FLUX.2 global route is capacity one and is ordered only as the primary of an editor-placed ADD job, with one-in-flight client admission. The decision-56 ban on capacity-one ordering stays everywhere else."*
  - In `src/image_correction/config.py`, `capacity_one_route_orderable` enforces:
    ```python
    return (
        global_projection
        and editor_placed
        and placement_fallback == "primary_only"
        and tuple(route_chain[:1]) == (route_id,)
    )
    ```
  - The capacity-one route can ONLY be ordered at index 0 (`route_chain[:1] == (route_id,)`). Any profile that attempts to order a capacity-one route at any subsequent index, or in a profile without `editor_placed_mode`, or with fallback other than `primary_only`, is rejected during configuration loading (`validate_correction_composition`).
  - At runtime, the capacity-one route serves *only* editor-placed ADD jobs; all other jobs skip it with zero calls and zero transport attempts.

- **Absence of Silent Fallback:**
  - When an editor-placed ADD job runs on `[flux2-klein-global-images-edit, flux2-klein-images-edit]`:
    - Route 0 (`flux2-klein-global-images-edit`) is mask-free (`mask_free=True`).
    - Route 1 (`flux2-klein-images-edit`) is mask-bound (`mask_free=False`).
    - If Route 0 is skipped or fails, the coordinator encounters Route 1:
      `route_ineligibility` evaluates `editor_placed and not mask_free` and returns `EDITOR_PLACED_ROUTE_MASK_BOUND`.
    - Route 1 is skipped with zero calls.
    - The coordinator settles the job with terminal exit `G34` (in automatic mode) with reason code `editor_placed_route_mask_bound`, or `FAILED` with `candidate_route_unsupported` (in manual mode).
    - It NEVER falls through to the native-mask route. Every outcome is named, recorded, and attributable.

### 2.3 Review Findings F3 & F4

- **F3 (Hypothesis property against real config):**
  - In `tests/unit/test_capacity_one_per_job.py`, `test_no_ordering_sends_a_job_to_a_route_that_may_not_serve_it` runs `@given` across permutations of routes `(FLUX_GLOBAL, FLUX_NATIVE, SDXL)`, fallbacks `("primary_only", "replan")`, and job kinds.
  - It runs real Pydantic validation via `RuntimeSettings.model_validate(payload)`.
  - It verifies against an independent oracle that whenever `FLUX_GLOBAL` is ordered, it must be at index 0 with `primary_only`, and that `_first_eligible_service_id` never routes a non-editor-placed job to `FLUX_GLOBAL`.

- **F4 (Admission timeout end-to-end):**
  - `test_an_admission_timeout_is_typed_releases_nothing_it_did_not_hold_and_leaks_no_call` pre-acquires all gate slots to force timeout expiry in `OpenAIImagesCorrectionRouteExecutor`.
  - The timeout cleanly raises `ImagesEditAdmissionTimeoutError(TimeoutError)`.
  - Result status is `PipelineStatus.TIMED_OUT` with reason `"editor_timed_out"`.
  - Zero mock requests are sent (`mock.requests == []`).
  - Active calls are cleaned up (`executor._calls == {}`).
  - No slot leaks: after the holders release, `gate._active` returns to 0 and subsequent acquisitions succeed.

### 2.4 Regression Analysis on Changed Lines

- **No widened authorization:**
  - `RouteFacts.editor_placed_only` is strictly typed as a boolean.
  - `RuntimeSettings.route_serves_editor_placed_only` evaluates `images.max_concurrent_requests == 1` across all configured OpenAI Images routes, preventing any capacity-one route from escaping the per-job restriction.
  - Defense-in-depth checks at `audit_plan` plan level, operator level, coordinator level, and executor request level guarantee fail-closed behavior.
- **No new false passes:**
  - Settling logic in `_skip_ineligible_route` preserves exit `G34` and `G25` integrity.
  - Mutants M1–M9 across all changed files were killed by the test suite.

---

## 3. Coverage Table

| Dimension | Scope / Items Checked | Status | Evidence / Notes |
|---|---|---|---|
| **1. Authorization & Permission** | Per-job scoping of capacity-one route; ADD-only editor-placed permission; exclusion of non-ADD, box ADD, F4 child, re-plan, resume, and multi-round requests | **CLEAN** | Full sweep verified. `route_ineligibility` returns `CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY` for any non-editor-placed job. Executor double-checks plan and request regions. |
| **2. Concurrency & Admission** | Client admission gate (`_TransportGate`); typed timeout; cancellation; gate release; listener 429 contract; section 8 compliance | **CLEAN** | Typed `ImagesEditAdmissionTimeoutError(TimeoutError)` verified end-to-end (F4). Slots released in `finally:`. Non-ADD jobs skip without serialization. |
| **3. Route Ordering & Fallback** | Primary-of-chain predicate (`route_chain[:1]`); refusal of trailing capacity-one routes; no silent fallback to mask route | **CLEAN** | `capacity_one_route_orderable` restricts capacity-one to index 0 of `primary_only` chain. Editor-placed jobs exit G34 (`editor_placed_route_mask_bound`) if global route fails; zero fallback leakage. |
| **4. Configuration Audit** | `route_serves_editor_placed_only` resolution; profile inertness; documentation updates (`configs/README.md`, `dev.yaml`, `R3-auto-add.md`) | **CLEAN** | Config audit rows complete. Dev profile remains inert (mask route primary) pending live GPU qualification. |
| **5. Tests & Mutants** | Real config Hypothesis property (F3); executor timeout test (F4); 21 new unit tests; 9/9 mutants killed | **CLEAN** | `test_capacity_one_per_job.py` covers all dispatch paths. All 9 attempt-3 mutants (M1–M9) killed by focused test suite. |

---

## 4. Re-Review Verdict

**ACCEPT**

The implementation in Attempt 3 fully and cleanly resolves F1, F3, and F4. Decision 300 is properly enforced per job, eliminating wrong-authorization scope and unwanted request serialization for non-ADD jobs, while maintaining strict fail-closed boundaries with no silent fallbacks.

---

## 5. Handoff Labels

- **Current status:** Re-review complete. Verdict is **ACCEPT**.
- **What was already done:** Single-pass re-review of `notes/delta.diff` (Attempt 3), verification of F1 fix across the full dispatch sweep table, verification of F3 property and F4 timeout test, verification of Decision 300 boundaries and absence of silent fallbacks.
- **What the next agent must do:**
  - PM: Merge and commit attempt 3 changes.
  - PM: Recompute golden profile SHA-256 digests in `tests/unit/test_auto_reference_off_golden.py` on merged bytes (F2).
  - GPU round: Execute live qualification steps 1–4, then step 5 (order switch to `[flux2-klein-global-images-edit, flux2-klein-images-edit]`).
- **What must not be repeated:** Do not re-evaluate or rerun tests on unchanged bytes. Do not order the global route as the sole route. Do not bypass the per-job `editor_placed_only` check.
