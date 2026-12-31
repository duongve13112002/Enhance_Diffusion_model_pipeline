> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Delta Re-Review: R3-FIX-282-A Attempt 2

**Reviewer Model Family:** Gemini (`fix282-edit-rereview-g`, Second Reviewer, Decision 112 step 4 / Decision 282h)  
**Target Delta:** `git diff 18146cae cf427eb7` (Attempt 2 against Attempt 1)  
**Scope:** ADD count cross-check anchoring, whole-numeral token boundaries, D4 chunked placement, sequential edit rounds, multi-kind ADD authorization, evidence hash scopes, regressions.  
**Mode:** Static Reasoned Code & Trace Inspection (Workspace adaptation: CPU-static only; no commands or tests executed; all claims are reasoned code proofs).

---

## Verdict

**ACCEPT**

**Rationale:**  
All blocking findings from Round 1 (Opus F1–F7, Gemini F-01–F-05) have been completely resolved in the delta. Specifically:
1. **Wrong-Authorization Defects (F1, F2 / F-01, F-02):** Resolved via whole-numeral token boundary anchoring (`_anchored_starts`, `numeral_tokens`) and strict prompt numeral coverage (`prompt_numerals_covered`). Sub-numeral slicing is structurally prevented across all Unicode numeral scripts and CJK runs; digit-free spans cannot authorize `delta` or `total` counts.
2. **D4 Chunking (F3 / F-04):** Successfully implemented in `PlacementSession`. Kinds requiring $> 64$ boxes are chunked in batches of 64, reserved boxes are tracked cumulatively, and merged boxes undergo strict full validation on original scene evidence.
3. **Sequential Mode Rounds (F4 / F-03):** Implemented in `reference_pass_execution.py` (`run_reference_passes`). Passes re-edit missing kinds up to `effective_edit_rounds` while preserving present kinds, and intermediate re-edits pass pipeline validation via `_re_edited`.
4. **Kind Cap Removal (F5):** The artificial 8-kind ceiling is eliminated for `vlm_reading`; plans are bounded only by protocol wire limits (`MAX_PLAN_KINDS = 64`) and context byte limits.
5. **Evidence Binding & Regressions (F6, F7):** `add_counts.py` and `edit_rounds.py` are integrated into all four hash-scope lists; WP9 profile derivation is restored by pinning `max_placements_per_audit` to 1; golden digests are re-pinned with documented rationales.

---

## Detailed Evaluation of Fix List Items

| Item | Round 1 ID | Status | Reasoned Evidence & Code Path |
|---|---|---|---|
| **F1: Digit-Free Spans** | Opus F1, Gemini F-02 | **FIXED** | [`src/image_correction/add_counts.py:241-246`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/src/image_correction/add_counts.py#L241-L246): `reading_supported` requires `reading.form is CountForm.ORDINAL` when `not values`. DELTA and TOTAL evaluate to `False` on digit-free spans. Furthermore, `prompt_numerals_covered` ([`add_counts.py:260-292`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/src/image_correction/add_counts.py#L260-L292)) called by `finalize_placements` ensures any unquantified digit-free reading fails closed if prompt numeral tokens are uncovered. |
| **F2: Numeral Slicing** | Opus F2, Gemini F-01 | **FIXED** | [`src/image_correction/add_counts.py:206-218`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/src/image_correction/add_counts.py#L206-L218): `_anchored_starts` calculates `interior = {boundary for start, end in numeral_tokens(prompt) for boundary in range(start + 1, end)}`. If `index in interior` or `index + len(span) in interior`, the start is rejected. `numeral_tokens` captures runs of digits/Han numerals joined by punctuation (`P*`), math (`Sm`), or spaces (`Zs`). Slicing digits out of "12", "1,200", or "十一" returns empty starts and fails closed. |
| **F3: D4 Chunking** | Opus F3, Gemini F-04 | **FIXED** | [`src/image_correction/observation_audit.py:2040-2230`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/src/image_correction/observation_audit.py#L2040-L2230): `PlacementSession` detects counts $> 64$ via `_chunk_count`. Successive chunk calls are scheduled via `next_call()`, supplying `already_placed` and `reserved_boxes`. `_admit_chunk` enforces exact expected counts and identical readings. Final merged boxes are validated via `_validate_placement(mode="merged")`. Counts $> 999$ fail closed as `REPLY_BOUNDS` parser limits via `count_above_bound`. |
| **F4: Sequential Rounds** | Opus F4, Gemini F-03 | **FIXED** | [`src/image_correction/reference_pass_execution.py:2330-2605`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/src/image_correction/reference_pass_execution.py#L2330-L2605): `run_reference_passes` runs a `while True` loop bounded by `rounds = effective_edit_rounds(...)`. Re-edits re-run with previous candidate and cumulative `masks`. `_pass_retryable` checks that violated requirements are an exact subset of the current pass's `edit_ids`; if an earlier kind is lost, it stops immediately. `_re_edited` in `correction_pipeline.py:1349` validates chained intermediate failures. |
| **F5: Kind Cap Removal** | Opus F5 | **FIXED** | [`src/image_correction/observation_audit.py:3169-3177`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/src/image_correction/observation_audit.py#L3169-L3177): For `vlm_reading`, `_placement_groups` removes the 8-kind ceiling, checking only `MAX_PLAN_KINDS = 64` (the ledger wire protocol limit). Calls are dynamically batched by context bytes (`max_placement_context_bytes`), not by fixed kind counts. |
| **F6: Hash Scopes** | Opus F6 | **FIXED** | Added `add_counts.py` and `edit_rounds.py` to `IMPLEMENTATION_FILES` in [`flux2_private_http.py:256, 276`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/src/image_correction/flux2_private_http.py#L256), [`gemini_reference_smoke.py:197, 208`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/src/image_correction/gemini_reference_smoke.py#L197), [`images_edit_served_evidence.py:256, 276`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/src/image_correction/images_edit_served_evidence.py#L256), and [`qwen21_qualification.py:369, 392`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/src/image_correction/qwen21_qualification.py#L369). |
| **F7: Regressions** | Opus F7 | **FIXED** | Reverted `max_placements_per_audit` to `le=1` across all profiles, eliminating the validator fallout in WP9 diagnostic tooling. Re-pinned 9 profile digests in [`tests/unit/test_auto_reference_off_golden.py:118-2963`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/tests/unit/test_auto_reference_off_golden.py#L118-L2963) with documented one-line rationales for `policy_sha256` default changes. Fixed candidate window in `test_wp8_live_process.py` and double probe in `test_openai_images_production_and_geometry.py`. |
| **P3-3: Hidden Source Default** | Opus P3-3 | **FIXED** | [`src/image_correction/config.py:5037, 7414`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/src/image_correction/config.py#L5037): `ExecutionSettings.max_edit_rounds` default changed to 1, and `RuntimeSettings` validator strictly enforces: `if "max_edit_rounds" not in self.execution.model_fields_set: raise ValueError(...)`. No correction profile can rely on a hidden default. |
| **P3-4: Profile Labels** | Opus P3-4 | **FIXED** | [`configs/README.md:18`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/configs/README.md#L18): Explicitly documented profiles with `max_edit_rounds: 1` as "rounds off" (single edit per route, no same-editor re-edit). `dev.yaml` and `r3-gen-8gb.example.yaml` generation correction rounds updated to 2 per Decision 282c. |
| **Q4: Planning Deadline** | Opus Q4 | **FIXED** | [`src/image_correction/audit_service.py:768-782`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/src/image_correction/audit_service.py#L768-L782): Monotonic timestamp `started` recorded at audit intake. Before each subsequent placement call, checks `elapsed + (1 + repairs) * request_timeout_seconds > planning_budget_seconds`. Overruns fail closed with `DEADLINE_EXCEEDED` / `automatic_add_deadline_exceeded`. |
| **Q1 & Note N084** | Opus Q1, P3-7, Gemini F-05 | **FIXED** | Note renumbered to [`docs/note/N084-r3-fix282-editing-rounds-multikind.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/fix282-edit-rereview-g/docs/note/N084-r3-fix282-editing-rounds-multikind.md), resolving collision with Arm B's N083. Documented Hugging Face card findings for Qwen3.5-2B/27B ("201 languages and dialects", benchmark disparity); marked dev `vlm_reading` provisional under D8. |

---

## Analysis of "Not Done as Listed" Items

### 1. Q8: H200 Fallback List (`configs/linux-h200.yaml`)
* **Implementer State:** Kept `fallback_service_ids: []` with an explanatory comment and an explicit negative test (`test_the_h200_283a_chain_is_refused_while_its_routes_are_unqualified`).
* **Evaluation:**
  - Decision 283a stated the H200 editor fallback chain is FLUX.2, then Qwen-Image-2.1, then SDXL.
  - However, under `review.mode: automatic` (the H200 configuration), `config.py:7485-7495` strictly forbids advertising non-production routes. Because FLUX.2-Klein-4B and Qwen-Image-2.1 have not been qualified live on H200 hardware, they remain `production_eligible: false`.
  - Declaring them in `fallback_service_ids` today causes `RuntimeSettings` validation to fail at configuration load time.
  - Furthermore, Section 10 of `CLAUDE.md` / `AGENTS.md` mandates: *"advertise only qualified combinations; never convert, relabel or substitute checkpoints."*
  - **Judgment:** Keeping `[]` in the active configuration while explicitly recording Decision 283a as blocked in profile comments and task files is the correct, truthful application of project rules. Advertising unqualified routes would be a direct violation of Section 10 and break server startup. The configuration comment and test properly hold the target sequence pending live qualification.

### 2. P3-6: Placement Fallback Behavior
* **Question:** Is a configured `fallback_service_ids` silently ignored for automatic ADD?
* **Evaluation:**
  - `fallback_service_ids` belongs to `CandidatePolicy` (the orchestrator's route chain for normal edit jobs).
  - An automatic ADD placement job is created with `AutomaticPlacementRecord` binding `ordered_service_ids[0]` and a frozen editor seed. This record binds the exact route for which the VLM proposed and validated the bounding boxes.
  - The store explicitly refuses re-dispatch (`correction_jobs.py:1297`, `test_dispatch_race_and_fallback_never_rearms`).
  - **Judgment:** This is not an "ignored setting" violation. `fallback_service_ids` is actively used by ordinary candidate correction. Placement jobs cannot fall back because VLM spatial proposals are topologically bound to the chosen route. This constraint is now clearly documented in `automatic_placement.py:228` and `configs/README.md`.

### 3. `max_placements_per_audit = 1` vs Safety Invariant I1
* **Question:** Is `max_placements_per_audit = 1` a real safety invariant or a disguised cap under Decision 278, given multi-kind and D4?
* **Evaluation:**
  - In `src/image_correction/observation_audit.py:3169-3177`, when `limits.count_reading` is enabled, `_placement_groups` does **not** enforce `max_placements_per_audit`. It admits all kinds up to `MAX_PLAN_KINDS = 64` (the ledger wire protocol limit).
  - `max_placements_per_audit` applies exclusively to the closed English grammar (`count_reading: closed_grammar`) and human F4 audit.
  - In closed English grammar, a lexicon-free parser cannot prove that two distinct nouns in a prompt name distinct entities rather than synonyms, hypernyms, or meronyms. Permitting multiple autonomous groups without human review would risk applying multiple edits/counts to overlapping concepts.
  - **Judgment:** `max_placements_per_audit = 1` is a legitimate, fail-closed safety invariant (I1) for closed grammar / human F4. It does not cap or constrain automatic multi-kind `vlm_reading` requests.

---

## Technical Audit of Riskiest New Code

1. **Shared Placement-Call Schedule (`PlacementSession`):**
   - Both live auditing (`audit_service._place_missing_objects`) and record replay (`automatic_placement.derive_selection`) drive the exact same `PlacementSession` instance.
   - Kind batching (`_placement_batches`) is deterministic: greedy packing in slot order bounded by `max_placement_context_bytes`.
   - Replay strictly checks `session.parse(call, pending.pop(0))`. Any missing, extra, or unparsable payload immediately raises `AutomaticPlacementError(REASON_PROPOSAL_INVALID)`. There is zero drift between audit execution and stored replay.

2. **Planning Deadline (`Q4`):**
   - Live audit checks elapsed monotonic time before every placement call.
   - The worst-case projection `(1 + repairs) * request_timeout_seconds` ensures that even if the call requires full schema repairs, it cannot overrun `planning_timeout_seconds`.
   - Overruns cleanly terminate with `PlacementCode.DEADLINE_EXCEEDED`, mapping to `automatic_add_deadline_exceeded`.

3. **64-Box Chunking (D4):**
   - Bounded by `COUNT_VALUE_MAX = 999` (parser bound) and `MAX_ADDED_INSTANCES = 64`.
   - Chunks are enforced sequentially: every intermediate chunk must provide exactly 64 boxes; the final chunk must provide the exact remainder.
   - Cumulative boxes are passed in `reserved_boxes` to prevent spatial reuse.
   - Any inconsistency in count, reading, or visibility immediately triggers `COUNT_INCONSISTENT` and halts the session fail-closed.
   - Merged validation runs across the entire box union via `_any_rectangles_intersect`, using a coordinate-compressed 2D boolean grid to guarantee $O(N)$ spatial verification without $O(N^2)$ pairwise blowup.

4. **Sequential Edit Rounds (`_pass_retryable`):**
   - Multi-kind sequential passes execute via `run_reference_passes`.
   - When a pass finishes `NOT_COMPLETED`, `_pass_retryable` checks whether all violated mandatory requirements belong strictly to the current pass's `edit_ids`.
   - If an earlier kind was corrupted or lost, `_pass_retryable` evaluates to `False`, immediately terminating the round loop.
   - Cumulative support masks are preserved, protecting earlier edits from unintended modification.

---

## Configuration Audit

| Item | Config Path | Validation | Profile Values | Override / Rejection Proof | Class |
|---|---|---|---|---|---|
| `execution.max_edit_rounds` | `ExecutionSettings.max_edit_rounds` | `ge=1, le=100`; required on correction runtimes | dev: 2, H200: 2, r1-c06: 1 | `test_a_correction_runtime_must_state_its_edit_rounds` | `configurable` |
| `candidate_policy.fallback_service_ids` | `CandidatePolicy.fallback_service_ids` | regex, disjoint, production-eligible | dev: `[]`, H200: `[]` | `test_the_h200_283a_chain_is_refused_while_its_routes_are_unqualified` | `configurable` |
| `automatic_add.max_placement_context_bytes` | `AutomaticAddSettings.max_placement_context_bytes` | `int > 0`, required for `vlm_reading` | 4096 (provisional D6) | `test_kinds_share_one_call_while_their_context_fits` | `configurable` |
| `placement_planning.planning_budget_seconds` | `PlacementLimits.planning_budget_seconds` | `0 < budget <= 3600` | dev: 720.0 | `test_a_call_that_cannot_fit_the_planning_budget_is_refused_by_name` | `configurable` |
| `max_placements_per_audit` | `PlacementPlanningSettings.max_placements_per_audit` | `ge=1, le=1` | 1 across all profiles | `test_placements_per_audit_stays_one` | `safety-bound` |
| `COUNT_VALUE_MAX` (999) | `add_counts.COUNT_VALUE_MAX` | Named refusal `REPLY_BOUNDS` | Internal constant | `test_a_cited_count_above_the_parser_bound_is_refused_by_name` | `protocol-bound` |
| `MAX_PLAN_KINDS` (64) | `observation_audit.MAX_PLAN_KINDS` | Stored evidence edit ceiling | Internal constant | `test_a_reading_plan_has_no_kind_cap_below_the_evidence_bound` | `protocol-bound` |
| `AUTOMATIC_PLACEMENT_MAX_BYTES` (2 MiB) | `automatic_placement.AUTOMATIC_PLACEMENT_MAX_BYTES` | Payload parse limit | Internal constant | `test_a_selection_the_record_cannot_hold_is_refused_by_name` | `protocol-bound` |

---

## Conclusion

The attempt-2 delta thoroughly resolves all wrong-authorization defects, implements approved D4 chunking and sequential rounds without regressions, restores diagnostic tooling compatibility, and maintains strict adherence to project configuration and safety invariants.

**Verdict: ACCEPT**
