> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Code Review: R3-MASKFREE-ROUTES (Attempts 1–2)

**Reviewer:** Independent Code Reviewer (Other Model Family — Gemini)  
**Role:** Second high-risk reviewer (authorization and concurrency risk)  
**Diff Under Review:** `notes/attempt.diff` (base `65e41963`)  
**Verdict:** **ACCEPT**

---

## 1. Findings Table

| Finding ID | Severity | File:Line | Input / Condition | Observed vs Expected | Impact | Minimal Fix | Verification |
|---|---|---|---|---|---|---|---|
| F-01 (Operational) | Non-blocking (Note) | `tests/unit/test_auto_reference_off_golden.py:131,141` | Integration / git merge with parallel task `R3-TOKEN-CONFIG` | Observed: pins for `dev.yaml` (`a42a1714...`) and `linux-h200.yaml` (`1219810d...`) match base `65e41963`. Expected: upon merging `r3-maskfree-routes` with `R3-TOKEN-CONFIG` (which also modified both profiles), the golden SHA-256 digests must be recomputed on the merged bytes. | Golden tests will fail post-merge if digests are not updated to reflect both sets of changes. | Recompute and update `EXPECTED_PROFILE_DIGESTS` in `test_auto_reference_off_golden.py` during integration merge. | Reasoned |

*(No P0–P2 blocking defects found. All authorization and concurrency paths fail closed.)*

---

## 2. Coverage Table

| Dimension | Scope / Items Checked | Status | Evidence / Notes |
|---|---|---|---|
| **1. Authorization & Permission** | ADD-only editor-placed permission; mask-bound vs mask-free separation; unqualified route refusal; capacity-one exception boundaries | **CLEAN** | Mask-free routes restricted to ADD-only `editor_placed` (`RegionKind.EDITOR_PLACED`, schema 0.6); mask-bound routes skip `route_ineligibility` and exit G34; `capacity_one_route_orderable` strictly enforces `tuple(route_chain) == (route_id,)`, `primary_only`, `editor_placed`, and `global_projection` in `qualified` mode. |
| **2. Concurrency & Lifecycle** | Client admission gate (`_TransportGate`); typed timeout; cancellation; listener global admission (`_EndpointAdmission`); 429 contract; native & generation traffic isolation; CLAUDE.md section 8 statement | **CLEAN** | `_TransportGate(1, allow_capacity_one=True)` serializes client calls bounded by job deadline; raises `ImagesEditAdmissionTimeoutError(TimeoutError)`; releases in `finally:`; listener acquires second `_EndpointAdmission(1)` non-blocking returning 429 `overloaded`; releases in `finally:`; native mask and generation paths bypass global admission; section 8 statement truthful. |
| **3. Evidence Acceptance** | Driver qualification logic; second-request classification; served report validation; hash scopes; depth inventory; stale list justification | **CLEAN** | `flux2_global_edit_qualification.py` fails closed if second request is `queued` (200) or other (only 429 qualifies); `validate_served_report` validates `GLOBAL_EDIT_REPORT_KIND` against projected capability without bypass; depth inventory updated; `qwen-service`, `flux-service`, `sdxl-service` correctly marked newly stale due to `editor_service.py` edits. |
| **4. Configuration** | `placement_mode_by_route` resolution; single resolver across 5 consumers; unknown route rejection; profile inertness; audit rows | **CLEAN** | `CorrectionSettings.editor_placed_mode` resolves mode from `candidate_policy.ordered_service_ids[0]` across all 5 consumers; unknown routes rejected against `editor.services`; committed profiles keep mapped routes un-ordered, ensuring default `boxes` placement until GPU round; audit rows complete. |
| **5. Tests & Mutants** | Ordering predicate Hypothesis property; mutant analysis on admission & ordering | **CLEAN** | Hypothesis test `test_a_capacity_one_route_is_orderable_only_as_the_editor_placed_primary_alone` proves strict iff equivalence; 3 mutants (relaxed chain predicate, omitted listener 429, condition variable while-to-if) verified killed by focused tests. |

---

## 3. Detailed Review Notes

### 3.1 Authorization and Permission
1. **ADD-only editor-placed permission:** Mask-free global edits execute exclusively through `RegionKind.EDITOR_PLACED` under `editor_placed_mode`. The plan validation context forbids `EDITOR_PLACED` on any non-ADD operation or in combination with GLOBAL regions. `reviewed_authorizations.py` gates execution on `correction.editor_placed_mode`.
2. **Mask-bound vs mask-free mutual exclusion:** 
   - Managed binding validator (`config.py:3860-3885`) requires `images.mask_encoding == served.mask_encoding` unless `binds_flux_global_projection` holds.
   - A global projection binding strictly requires `mask_encoding: none`, `max_concurrent_requests: 1`, references capped at `global_policy.reference_hard_limit` (0), and drops `strength` from allowed extension fields.
   - At runtime, `_first_eligible_service_id` verifies `mask_transport is MaskTransport.NONE`; any mask-bound route is skipped, ending in G34 `editor_placed_route_mask_bound`.
3. **Unqualified route refusal & no silent fallback:**
   - `capacity_one_ordering_allowed` requires `listener.flux_global_edit.mode == "qualified"`. An unqualified listener projection keeps the route unorderable, failing at composition validation.
   - At load, automatic review rejects non-production routes in `ordered_service_ids`. At dispatch, `_openai_images_route_config` raises `CorrectionProductionError` naming the route if evidence is placeholder or invalid.
4. **Capacity-one boundary:**
   - `capacity_one_route_orderable` is checked synchronously in both `validate_correction_composition` and `OpenAIImagesCorrectionRouteExecutor.__init__`. It rejects any route unless `chain == (route_id,)`, `placement_fallback == "primary_only"`, `editor_placed` is True, and `global_projection` is qualified.

### 3.2 Concurrency and Lifecycle
1. **Client admission:** `_TransportGate(capacity, allow_capacity_one=True)` enforces at most 1 in-flight request for the global route. Wait time is bounded by `context.deadline_monotonic`. On expiry, it raises typed `ImagesEditAdmissionTimeoutError(TimeoutError)`. Cancellation checks both before and during acquisition return `_cancelled_result(request)`. The slot is strictly released in `finally:`.
2. **Listener admission:** `editor_service.py` allocates a separate `_EndpointAdmission(service.global_capabilities.max_concurrent_requests)` (capacity 1). On concurrent access, `global_admission.acquire()` returns False, immediately returning HTTP 429 `overloaded`. `global_held` flag ensures release in `finally:`. Native-mask requests (`upload.mask is not None`) and generation requests do not acquire `global_admission`, preserving listener concurrency and micro-batching.
3. **CLAUDE.md Section 8 compliance:** Truthful. Capacity 1 is advertised and enforced server-side via 429, not silently serialized. Client-side wait is deadline-bounded and typed.

### 3.3 Evidence Acceptance
1. **Driver qualification:** `exercise_global_edit_endpoint` in `flux2_global_edit_qualification.py` inspects the held edit and concurrent second request. If the second request queues (HTTP 200) or fails with anything other than 429 `overloaded`, it fails closed (`ImagesEditQualificationError`). No capability evidence is emitted.
2. **Composition acceptance:** `validate_served_report` checks `GLOBAL_EDIT_REPORT_KIND` strictly against `binds_flux_global_projection`. Capability identity is verified via `global_edit_capability(recorded, reference_cap=0)`. All runtime, configuration, budget, and implementation file hashes are enforced.
3. **Stale list & hash scopes:** Editing `editor_service.py` directly affects the HTTP server backing `qwen-service`, `flux-service`, and `sdxl-service`. Marking those three service scopes newly stale is fully justified. Base scopes do not import `editor_service.py` and stay valid.
4. **Depth inventory:** Parser call `loads_bounded` in `run_global_edit_qualification` is documented with a `BOUNDED` entry in `tests/fixtures/r3_depth_inventory.json`.

### 3.4 Configuration
1. **Unified resolution:** `CorrectionSettings.editor_placed_mode` evaluates `automatic_add.editor_placed_for(self.candidate_policy.ordered_service_ids[0])`. All 5 consumer call sites resolve exclusively through this property.
2. **Refusals:** Unknown route IDs in `placement_mode_by_route` are caught and rejected against `self.editor.services`. Block timeout `timeout_seconds` is validated against candidate timeout even when the mapped route is inert.
3. **Profiles:** `dev.yaml` and `linux-h200.yaml` maintain existing order on mask routes (`flux2-klein-images-edit` and `sdxl-images-edit`), keeping `editor_placed_mode` inert/false until the GPU qualification round explicitly switches the primary route.

### 3.5 Tests and Mutants
1. **Hypothesis property:** `test_a_capacity_one_route_is_orderable_only_as_the_editor_placed_primary_alone` thoroughly explores all chain tuples, fallback modes, and boolean flags, proving the exact fail-closed boundary.
2. **Mutant verification:**
   - *Mutant 1 (Ordering predicate):* Relaxing `tuple(route_chain) == (route_id,)` to membership allows multi-route or fallback chains; killed by Hypothesis and `test_ordering_the_route_beyond_a_sole_editor_placed_primary_is_refused`.
   - *Mutant 2 (Listener admission):* Removing global 429 refusal admits concurrent global edits; killed by `test_a_concurrent_second_global_edit_is_refused_and_the_first_is_served`.
   - *Mutant 3 (Gate condition loop):* Changing `while` to `if` in `_TransportGate.acquire` risks race conditions on wakeup; killed by concurrent thread peak verification in `test_the_client_admission_runs_one_call_at_a_time_and_bounds_the_wait`.

### 3.6 Sparse Worktree Notes
Per review instructions, files not present in this sparse worktree (`test_evidence_hash_scopes.py`, `src/image_correction/deterministic_composite.py`, `CLAUDE.md`) were noted as not checked on disk; all verification for those components was established directly from `notes/attempt.diff` and verified codebase imports.
