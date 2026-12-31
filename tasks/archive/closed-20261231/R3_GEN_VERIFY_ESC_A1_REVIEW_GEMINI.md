> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review Report: R3-GEN-VERIFY-ESC (Attempt 1)

**Reviewer:** Gemini (first full reviewer, effort: high)  
**Task:** R3-GEN-VERIFY-ESC (R-243, "Nối vào sinh ảnh"), attempt 1  
**Base Commit / Branch:** `d2b3d0f7` / `r3-gen-verifyesc-20261011` (worktree `r3-gen-verifyesc`)  
**Date:** 2026-10-11  
**Target File Modified:** `out/review.md`  

---

## 1. Executive Verdict

### **Verdict: PASS**

The implementation of R3-GEN-VERIFY-ESC attempt 1 satisfies all core requirements of R-243, Decision 236, Decision 245, and Decision 248 (points 1–5). The high-risk trust boundary between local VLM verification and cloud-escalated Claude Haiku 5.5 is fail-closed across every analyzed failure and attack vector.

Specifically:
1. **No False Pass Invariant Maintained:** The generation-only `resolve_review=True` option in `merge_verification_payloads` re-derives `ACCEPT` strictly when all checks are `SATISFIED`, all preservation checks `PASSED`, and zero uncertainties or new issues exist from either local Qwen or cloud Claude. It never lifts `REJECT`, never upgrades a local `VIOLATED` check, and leaves correction behavior byte-for-byte unaffected (`resolve_review=False` default).
2. **Decision 248 Compliance Verified:**
   - **248.1 (Local-First):** Phase 1 verifies all $n$ candidates locally via `_verify_locally`. Phase 2 escalates at most one candidate: the top-ranked candidate whose local verification failed with a retryable VLM error or returned `UNVERIFIABLE`, provided it was not already locally violated (`NOT_COMPLETED`).
   - **248.2 (Dedicated Disagreement Record):** Schema `claude-generation-verification-disagreement-v1` durably records disagreements without a `source_sha256` field, binding candidate index, ledger digest, and references digest.
   - **248.3 (Stricter Verdict Wins):** Disagreements between local `SATISFIED` and Claude `VIOLATED` merge as `VIOLATED`, forcing candidate status to `NOT_COMPLETED`. Decision 245c remains strictly scoped to global-edit structural comparison in correction.
   - **248.4 (Automatic References Blocked):** Guarded `AutomaticReferenceImage` objects without cloud release block escalation at both the acceptance driver layer (`claude_escalation_blocked_automatic_reference`) and verifier preflight layer (`claude_automatic_reference_not_qualified`), leaving the candidate unverified.
   - **248.5 / 245 (Shared Cap and Day Share):** Generation and correction share the exact same `ClaudeCallLedger` and `ClaudeEscalationController`. The 3-call per-job cap and 10-call per-day rolling budget are atomically serialized via SQLite `BEGIN IMMEDIATE`.
3. **Trust & Provenance Integrity:** Dual-verifier trust is enforced (`is_trusted_verifier` checks both local and cloud verifiers). Unlabelled Claude evidence is strictly rejected by `judge_candidate` and `CandidateVerdict._require_bound_evidence`. Final provenance retains the candidate's canonical `request_id`.
4. **Scope & Closure Bounds:** Import closure has not grown (the acceptance driver uses a `Protocol`; stages use lazy imports). Hash scope tests remain untouched. All committed profiles keep escalation disabled. All 29 pre-mortem attack scenarios are covered by tracked tests or established ledger semantics.

---

## 2. Findings Table

| Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class & Sibling Sweep |
|---|---|---|---|---|---|---|
| *None* | N/A | N/A | No P0, P1, or P2 blocking defects were found. | N/A | Reasoned & inspected | N/A |

*Note on P3 / Non-blocking Architectural Note:*
- **PM Decision (Window-Trigger Semantics under 248.1):** As logged in `notes/R3_GEN_VERIFY_ESC_TASK.md`, the failure-rate window trigger is evaluated once per job after Phase 1. A window-routed job escalates at most one candidate (the top-ranked failing one) and records zero local outcomes. Non-window jobs record one local outcome per job (`failed = any(attempted)`). This decision avoids skewing the window failure denominator by $n$ and is fully tested and verified.

---

## 3. Comprehensive Coverage Table

| Dimension | Primary Sources & Code Locations | Status | Verification Evidence / Catching Test |
|---|---|---|---|
| **1. False Pass: `resolve_review` Gate** | `verification_merge.py:218-227` | CLEAN | `test_resolve_review_is_opt_in_and_never_lifts_a_rejection`<br>Requires `recommendation is REVIEW`, `not uncertainties`, `not local.new_issues`, `not claude.new_issues`, all checks `SATISFIED`, all preservation checks `PASSED`. |
| **2. False Pass: Stricter Verdict Precedence** | `verification_merge.py:88-97, 142-156` | CLEAN | `test_the_stricter_verdict_wins_and_a_disagreement_is_recorded`<br>`_choose` selects `VIOLATED` over `SATISFIED` when either verifier fails a check. |
| **3. False Pass: Local Violated Candidate Escalation Block** | `generation_acceptance.py:328-336` | CLEAN | `test_a_locally_violated_candidate_is_never_escalated_so_claude_cannot_upgrade_it`<br>Candidate with local `NOT_COMPLETED` is filtered out before escalation dispatch. |
| **4. False Pass: Empty or Partial Requirements Reply** | `visual_verifier.py:1214-1237`<br>`verification_contracts.py:validate_payload` | CLEAN | `test_claude_never_adds_a_requirement_it_was_not_asked_about`<br>`VerificationPayload.validate_payload` enforces complete bijection between payload checks and frozen registry requirements. |
| **5. False Pass: Unlabelled Claude Evidence** | `generation_acceptance.py:172-175, 376, 927-928` | CLEAN | `test_unlabelled_claude_evidence_is_refused_by_the_verdict`<br>`_unlabelled_claude(provenance)` triggers `GenerationAcceptanceError("verification_claude_unlabelled")`. |
| **6. False Pass: Capped Job** | `generation_acceptance.py:420, 986-995` | CLEAN | `CandidateVerdict._require_complete_pass` strictly fails if `cap_reasons` is non-empty. Demotes to `COMPLETED_UNVERIFIED`. |
| **7. False Pass: Stale / Cross-Candidate Report Swap** | `generation_verification_escalation.py:173-178`<br>`generation_acceptance.py:370-375, 921-926` | CLEAN | `test_an_escalated_report_is_bound_to_its_own_candidate_and_ledger`<br>Byte and digest bindings re-verified at acceptance: candidate SHA-256, original prompt SHA-256, ledger SHA-256, references SHA-256. |
| **8. False Pass: Candidate Index Swap** | `generation_acceptance.py:361, 371, 923` | CLEAN | `test_reu01_report_of_another_candidate_index_is_refused`<br>`provenance.request_id` must match `candidate_request_id(job_id, candidate.index)`. |
| **9. False Pass: Correction Behavior Invariance** | `verification_merge.py:113`<br>`visual_composition.py:893-924` | CLEAN | `merge_verification_payloads` defaults to `resolve_review=False`. Correction does not pass `resolve_review`, preserving stricter recommendation behavior. |
| **10. 248.1: Local-First Two-Phase Driver** | `generation_acceptance.py:1454-1514` | CLEAN | `test_all_candidates_verify_locally_then_one_claude_call_for_the_top_failing_one`<br>Phase 1 executes `_verify_locally` for all $n$. Phase 2 targets only the single top-ranked candidate needing escalation. |
| **11. 248.2: Disagreement Record Schema (No Source Digest)** | `verification_merge.py:39, 264-281, 332-368` | CLEAN | `test_the_generation_disagreement_record_binds_candidate_ledger_and_references`<br>Schema `claude-generation-verification-disagreement-v1` records candidate index, ledger digest, reference digest; omits `source_sha256`. |
| **12. 248.3: Disagreement Ends NOT_COMPLETED** | `generation_acceptance.py:946-947, 988-989` | CLEAN | `test_the_stricter_verdict_wins_and_a_disagreement_is_recorded`<br>Disagreement merges check as `VIOLATED`, triggering `mandatory_requirement_failed` hard reason and `NOT_COMPLETED` status. Decision 245c isolated to correction. |
| **13. 248.4: Automatic References Block Escalation** | `generation_acceptance.py:339-342`<br>`visual_verifier.py:816-820`<br>`claude_visual_transport.py:76-77` | CLEAN | `test_automatic_references_block_the_escalation_and_the_candidate_stays_unverified`<br>`test_the_claude_verifier_itself_refuses_an_automatic_reference`<br>Blocked at driver, verifier preflight, and transport levels. |
| **14. 248.5 / 245: Shared 3-Call Job Cap** | `claude_call_ledger.py:330-334, 347`<br>`claude_escalation.py:48-58` | CLEAN | `test_the_three_call_job_cap_is_shared_with_the_other_roles`<br>Shared `escalation_job_id` spans planner, prompt enhancer, and verification roles. |
| **15. 248.5 / 241: Shared Daily Cap (10 Calls/Day)** | `claude_call_ledger.py:336-340, 348` | CLEAN | `test_the_day_share_is_shared_with_correction_jobs`<br>Rolling 24-hour window counts across generation and correction jobs. |
| **16. Atomic Budget Reservation under Concurrency** | `claude_call_ledger.py:239, 295-360` | CLEAN | `test_concurrent_jobs_reserve_the_last_day_slot_exactly_once`<br>SQLite `BEGIN IMMEDIATE` guarantees atomic check-and-insert for reservations; in-flight calls count toward caps. |
| **17. Failure-Rate Window Routing** | `claude_call_ledger.py:500-549`<br>`generation_acceptance.py:314-322` | CLEAN | `test_a_window_routed_job_escalates_with_the_window_trigger_and_adds_no_local_outcome`<br>Evaluated once per job; window-routed jobs write no local outcome row. |
| **18. Verifier Trust Needs Both** | `visual_verifier.py:494-502` | CLEAN | `test_trust_needs_both_verifiers`<br>`is_trusted_verifier` returns `False` if `local_provenance` is untrusted or Claude relation fails independence scope. |
| **19. Request ID Separation** | `generation_verification_escalation.py:124-127, 190-202` | CLEAN | `GenerationVerificationEscalation.validate_local_record` asserts `claude_evidence_request_id != local_evidence_request_id`. Final report restores candidate `request_id`. |
| **20. Spatial EXIF & Canonical Headers** | `visual_verifier.py:822-827` | CLEAN | `test_claude_refuses_noncanonical_spatial_exif_before_any_dispatch`<br>Preflight rejects non-canonical orientation metadata before dispatch. |
| **21. Unicode / Multibyte Prompt Binding** | `generation_acceptance.py:933`<br>`visual_verifier.py:785` | CLEAN | `test_a_multibyte_prompt_binds_identically_across_local_claude_and_verdict`<br>Prompt digest bound strictly from trusted ledger `original_prompt_sha256`. |
| **22. Disagreement Record Path Traversal & Failure** | `verification_merge.py:378-401` | CLEAN | `test_an_unwritable_disagreement_record_discards_the_merge`<br>`paths.resolve` enforces containment within `runs/`. Write error fails closed and discards merge. |
| **23. Import Closure & Hash Scope Invariance** | `generation_acceptance.py:79, 155-183`<br>`generation_pipeline_runtime.py:607-609` | CLEAN | Uses `typing.Protocol` for `GenerationEscalation`; imports `ClaudeGenerationEscalation` lazily inside runtime factory. Hash scope tests unchanged. |
| **24. Committed Profiles Escalation Off** | `configs/dev.yaml:2160, 2168`<br>`configs/linux-h200.yaml:1326, 1334`<br>`configs/evaluation/r3-gen-8gb.example.yaml`<br>`configs/claude-vlm.example.yaml:60` | CLEAN | Verified in files: `claude.escalation.enabled: false` and `roles.verification.enabled: false`. Only enabled in overlay `claude-escalation.example.yaml`. |
| **25. Configuration Audit & Literal Classes** | `notes/R3_GEN_VERIFY_ESC_TASK.md:82-98`<br>`config.py:7046-7052` | CLEAN | 12 audited settings mapped to exact classes: `configurable`, `protocol-bound`, `artifact-bound`, `safety-bound`. No unclassified literals. |
| **26. Pre-Mortem Attack Catalogue Coverage** | `notes/R3_GEN_VERIFY_ESC_PREMORTEM_GEMINI.md` | CLEAN | All 29 pre-mortem rows verified as covered by tracked tests or inherited ledger mechanics. |

---

## 4. In-Depth Technical Verification

### 4.1 Dimension 1: False Pass Prevention & `resolve_review`
The primary concern of this integration is ensuring that introducing `resolve_review=True` does not create any bypass allowing an unverified, defective, or partially-evaluated candidate to achieve `PASSED_AUTOMATED_CHECKS`.

In `src/image_correction/verification_merge.py` (lines 218–227):
```python
recommendation = max(
    (local.recommendation, claude.recommendation), key=_RECOMMENDATION_RANK.__getitem__
)
if (
    resolve_review
    and recommendation is VerificationRecommendation.REVIEW
    and not uncertainties
    and not local.new_issues
    and not claude.new_issues
    and all(item.status is RequirementStatus.SATISFIED for item in checks)
    and all(item.status is PreservationStatus.PASSED for item in preservation_checks)
):
    recommendation = VerificationRecommendation.ACCEPT
```

Every clause of this gate was audited:
1. **Never lifts `REJECT`:** If either local or Claude reported `REJECT`, `recommendation` evaluates to `REJECT` (`_RECOMMENDATION_RANK[REJECT] == 2`). Because `recommendation is VerificationRecommendation.REVIEW` evaluates to `False`, the gate is bypassed.
2. **Never ignores unresolved uncertainties:** `uncertainties` contains all local uncertainties not matching `unverified_check_uncertainty("requirement", ref.check_id)` for filled checks, plus all Claude uncertainties. If any string remains, `not uncertainties` evaluates to `False`.
3. **Never ignores new issues:** If either local or Claude returned a new issue (e.g. background damage detected during observation verification), `not local.new_issues and not claude.new_issues` evaluates to `False`.
4. **Requires unanimous `SATISFIED` on checks:** If any requirement check is `UNVERIFIABLE` or `VIOLATED`, `all(item.status is RequirementStatus.SATISFIED for item in checks)` evaluates to `False`.
5. **Fail-closed candidate acceptance:** In `judge_candidate` (lines 996–1006) and `CandidateVerdict._require_complete_pass` (lines 412–432), a verdict can achieve `PASSED_AUTOMATED_CHECKS` only if `total >= 1`, `satisfied == total`, `unverifiable == 0`, `violated == 0`, `identity_matches == identity_total`, `cap_reasons` is empty, and `payload.recommendation is VerificationRecommendation.ACCEPT`.

### 4.2 Dimension 2: Decision 248 Invariants
- **248.1 (Local First, Top Failing Only):** In `accept_generation_candidates` (`generation_acceptance.py`), Phase 1 iterates through all candidates and executes `_verify_locally`. In Phase 2 (`_escalate`), verdicts are ordered via `_ordered(tuple(verdicts), mode)`. The target candidate is selected via:
  ```python
  target = next(
      (
          locals_[item.candidate_index]
          for item in ranked
          if failed[item.candidate_index] is True
          and item.status is not FinalResultStatus.NOT_COMPLETED
      ),
      None,
  )
  ```
  This guarantees that:
  - Candidates that passed locally are never escalated.
  - Candidates that failed with a known local violation (`NOT_COMPLETED`) are never escalated (M1 killed).
  - Only the single top-ranked candidate needing escalation receives a Claude call.
- **248.2 (Generation Disagreement Record):** Implemented in `write_generation_disagreement_records` using schema `claude-generation-verification-disagreement-v1`. The dataclass `GenerationDisagreementBinding` binds `candidate_index`, `candidate_sha256`, `ledger_sha256`, and `references_sha256`. It omits `source_sha256` (M8 killed).
- **248.3 (Disagreement Merges VIOLATED):** In `merge_verification_payloads`, `_choose` ranks `VIOLATED` over `SATISFIED`. When local is `SATISFIED` and Claude is `VIOLATED` (or vice versa), the check status merges as `VIOLATED` and registers in `disagreements`. In `judge_candidate`, `violated > 0` appends `mandatory_requirement_failed` to `hard` reasons, setting status to `NOT_COMPLETED`. Decision 245c does not apply to generation.
- **248.4 (Automatic References Blocked):** Guarded references are rejected before network transport in:
  1. `_escalate`: `if any(isinstance(item.image, AutomaticReferenceImage) for item in refs): target.escalation_failure = "blocked_automatic_reference"; return None`.
  2. `VisualVerifier._claude_preflight`: raises `VisualVerifierError("claude_automatic_reference_not_qualified")`.
  3. `ClaudeVisualVerifierTransport`: raises `ValueError("Claude automatic-reference transport is unsupported")`.
- **248.5 / 245 (Shared Cap & Day Share):** `generation_pipeline_runtime.py` composes `ClaudeGenerationEscalation` on the same `ClaudeEscalationController` that serves the planner and enhancer. Call reservations use `job_id = context.job_id` and role `"verification"`, counting against the shared 3-call per-job budget and 10-call per-day profile budget.

### 4.3 Dimension 3: Concurrency and SQLite Reservation
In `ClaudeCallLedger.reserve_escalation` (`claude_call_ledger.py`, lines 295–360):
- Transaction opens with `connection.execute("BEGIN IMMEDIATE")`.
- SQLite serializes concurrent transactions before calculating spend counts.
- Spend counts include all states in `_SPEND_STATES = ("reserved", "dispatch_started", "succeeded", "ambiguous")`.
- In-flight calls from concurrent candidates or parallel jobs hold their slots immediately upon reservation.
- Tested under concurrent asyncio execution in `test_concurrent_jobs_reserve_the_last_day_slot_exactly_once`, proving that exactly one job acquires the final remaining slot.

### 4.4 Dimension 4: Window Trigger Semantics
In `_escalate` (`generation_acceptance.py`, lines 314–318):
- `window_route(job_id)` is queried once per job.
- If routed by window (`window_routed is True`), trigger is `"failure_rate_window"` and `record_local` is skipped.
- If not window-routed, `record_local(job_id, failed=any(attempted))` records exactly one outcome per job.
- Mutant M6 (`record_local` called unconditionally) was shown to survive as equivalent because `ClaudeCallLedger.record_local_outcome` independently checks `claude_escalation_routes` and skips recording for routed jobs.

### 4.5 Dimension 5: Provenance & Evidence Binding
- `GenerationVerificationProvenance` has been extended with:
  - `verifier_provider_id: Literal["qwen", "claude-api"]`
  - `verifier_runtime_revision: RegistryId | None` (strictly matching `CLAUDE_RUNTIME_REVISION` for `claude-api`)
  - `escalation: GenerationVerificationEscalation | None`
- Provenance requires both verifiers to be trusted:
  ```python
  @property
  def is_trusted_verifier(self) -> bool:
      local = None if self.escalation is None else self.escalation.local_provenance
      if local is not None and not local.is_trusted_verifier:
          return False
      return verification_trust(self.relation, self.independence_scope)
  ```
- Unlabelled Claude evidence (`_unlabelled_claude`) is blocked in `judge_candidate` and `CandidateVerdict._require_bound_evidence` (M5 killed).
- Request ID separation is preserved: the final provenance keeps the candidate's canonical `request_id` (M7 killed), while Claude's distinct request ID (`claude-escalation.<40 hex>`) is recorded inside the escalation label.

---

## 5. Mutant Review and Analysis

The 11 implementer mutants were analyzed and confirmed:
- **M1 (Escalate locally violated candidate):** KILLED. Filter `item.status is not FinalResultStatus.NOT_COMPLETED` ensures violated candidates are not escalated.
- **M2 (Drop automatic reference block):** KILLED. Tested by `test_automatic_references_block_the_escalation_and_the_candidate_stays_unverified`.
- **M3 (`resolve_review` ignores local issues):** KILLED. Tested by `test_resolve_review_is_opt_in_and_never_lifts_a_rejection`.
- **M4 (Merge does not resolve review):** KILLED. Tested by `test_all_candidates_verify_locally_then_one_claude_call_for_the_top_failing_one`.
- **M5 (Unlabelled Claude evidence accepted):** KILLED. Tested by `test_unlabelled_claude_evidence_is_refused_by_the_verdict`.
- **M6 (Window-routed job also calls `record_local`):** SURVIVED AS EQUIVALENT. `ClaudeCallLedger.record_local_outcome` already rejects window-routed jobs by inspecting `claude_escalation_routes`.
- **M7 (Final provenance keeps Claude request ID):** KILLED. Tested by `test_an_escalated_report_is_bound_to_its_own_candidate_and_ledger`.
- **M8 (Record carries source digest):** KILLED. Tested by `test_the_generation_disagreement_record_binds_candidate_ledger_and_references`.
- **M9 (Local outcome always failed):** KILLED. Tested by `test_a_job_with_only_usable_local_verdicts_never_escalates`.
- **M10 (Trust ignores local verifier):** KILLED. Tested by `test_trust_needs_both_verifiers`.
- **M11 (Runtime composes escalation without cloud):** KILLED. Tested by `test_the_escalation_is_composed_only_for_a_job_that_allows_the_cloud`.

---

## 6. Verification and Audit Statement

1. **Workspace Boundary:** All inspections and evidence reviews were conducted strictly within `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\agy-work\genverifyesc-review-g`.
2. **Secrets Protection:** No files in `.secrets/` were read, cited, or exposed.
3. **Primary Source Fidelity:** Every claim and invariant cites the exact repository file and line number.
4. **Known Failures Excluded:** As instructed, pre-existing failures in `test_auto_reference_reader_inventory.py` and `test_verifier_select.py` at INT `d2b3d0f7` were ignored.
5. **Clean Exit:** No background tasks, subprocesses, or sockets were spawned or left active.

---
**Final Recommendation:** Approve R3-GEN-VERIFY-ESC attempt 1 for integration into `main`. The PM may proceed with committing, updating documentation indices, and running integration sweeps.


## Attempt 2 delta re-review (Gemini, verbatim from .tmp/agy-work/genverifyesc-a2-review-g/out/review.md)

# Delta Re-Review Report: R3-GEN-VERIFY-ESC (Attempt 2)

- **Reviewer:** Gemini (delta re-reviewer, effort: high)
- **Task:** R3-GEN-VERIFY-ESC (R-243, "Nối vào sinh ảnh"), attempt 2
- **Risk Profile:** High risk (paid Claude calls, automatic acceptance)
- **Target File Modified:** [`out/review.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/out/review.md)
- **Base Commit / Branch:** `d2b3d0f7` / `r3-gen-verifyesc-20261011` (worktree `r3-gen-verifyesc`)
- **Diff Evaluated:** [`notes/delta.diff`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/notes/delta.diff) (Attempt 1 `0cf68195` to Attempt 2)

---

## 1. Executive Verdict

### **Verdict: PASS**

The changes introduced in Attempt 2 of R3-GEN-VERIFY-ESC resolve all findings (F1, F2, F3) from Attempt 1 without introducing regressions in correction behavior, cap enforcement, day-share budgets, or selection ordering. The high-risk trust boundary between local VLM verification and cloud-escalated Claude Haiku 5.5 remains strictly fail-closed.

Key delta conclusions:
1. **F1 Resolution Verified:**
   - When any candidate passes locally (`any(item.passed for item in verdicts)`), [`_escalate`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1335-L1416) immediately records `failed=False` via [`record_local`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1362) and returns `None` before [`window_route`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1385) is evaluated. No Claude call is made, no day-share slot is reserved, and no window cooldown slot is consumed.
   - The new predicate [`_fill_can_lift`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1319-L1333) screens candidates whose shortfalls cannot be overcome by Claude verification (`NOT_COMPLETED`, job cap reasons, settled identity failure or mismatch). This prevents wasting the single Claude call on unliftable candidates and prevents starving lower-ranked liftable candidates.
   - It is proven mathematically and structurally that [`_fill_can_lift`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1319-L1333) never skips an escalation that Decision 248.1 requires, never conceals local failures from the failure-rate window, and that violated requirements remain unliftable under Decision 248.3.
2. **F2 Resolution Verified:**
   - The window accounting rule ("one outcome per job, `failed = any(attempted)`") is pinned by explicit boolean assertions in [`test_all_candidates_verify_locally_then_one_claude_call_for_the_top_failing_one`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L275-L309) and the new [`test_a_job_with_no_liftable_candidate_records_one_failed_outcome_when_any_failed`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L349-L360), killing reviewer mutant RM-A (`any` -> `all`).
3. **F3 Resolution Verified:**
   - A dedicated Hypothesis property test [`test_property_resolve_review_never_lifts_a_rejection_or_an_open_item`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L573-L606) validates that [`merge_verification_payloads`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py#L108-L248) with `resolve_review=True` never upgrades a `REJECT` or a `REVIEW` containing open uncertainties, killing mutants RM-C and RM-D.
   - The docstring of [`merge_verification_payloads`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py#L114-L122) was updated to accurately state the strictness of `resolve_review`.
4. **Zero Regressions:**
   - Correction behavior is untouched (`resolve_review` defaults to `False`; no logic edits to [`verification_merge.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py)).
   - Cap and day-share enforcement remains shared, atomic, and unspent on unneeded paths.
   - Candidate selection ordering in [`rank_candidates`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1071-L1080) and [`_ordered`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1064-L1069) is fully preserved.

---

## 2. Per-Finding Table (Attempt 1 Findings F1–F3)

| Finding | Original Severity | Status in Attempt 2 | Description & Fix Verification | Primary Evidence / Catching Test |
|---|---|---|---|---|
| **F1** | P2 (blocking) | **RESOLVED** | **Early return on local pass & unliftable candidate screening:**<br>1. If `any(item.passed for item in verdicts)`, [`_escalate`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1359-L1363) records `failed=False` and exits before `window_route`. Zero calls, zero reservations, zero window routes.<br>2. [`_fill_can_lift`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1319-L1333) filters candidates with `NOT_COMPLETED`, `cap_reasons`, settled `identity_failure`, or `identity_matches != identity_total`. Lower-ranked liftable candidates are not starved.<br>3. When no target is selected or references are blocked, [`_escalate`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1376-L1382) records `failed=any(attempted)` without routing. | [`test_a_local_pass_means_no_candidate_needs_claude`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L290-L314)<br>[`test_a_candidate_no_fill_can_lift_is_not_escalated`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L328-L347)<br>[`test_the_escalation_is_composed_only_for_a_job_that_allows_the_cloud`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_pipeline_runtime.py#L716-L730) |
| **F2** | P3 | **RESOLVED** | **Window outcome boolean pinning:**<br>The 3-candidate test previously asserted only `row[:2]`. It now asserts `outcomes(store) == [(JOB_ID, "verification", 1)]`. Added [`test_a_job_with_no_liftable_candidate_records_one_failed_outcome_when_any_failed`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L349-L360) verifying mixed outcome evaluation where all candidates are unliftable. Mutant RM-A (`any` -> `all`) is cleanly killed. | [`test_all_candidates_verify_locally_then_one_claude_call_for_the_top_failing_one`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L308)<br>[`test_a_job_with_no_liftable_candidate_records_one_failed_outcome_when_any_failed`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L349-L360) |
| **F3** | P3 | **RESOLVED** | **Hypothesis property test for `resolve_review` invariants:**<br>Added [`test_property_resolve_review_never_lifts_a_rejection_or_an_open_item`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L573-L606) sampling over real observation payloads, clean `REJECT`, clean `REVIEW`, and `REVIEW` with open uncertainties. Confirms `REJECT` is never lifted and uncertainties block `ACCEPT`. Mutants RM-C and RM-D are killed. Fixed docstring in [`merge_verification_payloads`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py#L114-L122). | [`test_property_resolve_review_never_lifts_a_rejection_or_an_open_item`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L573-L606)<br>[`verification_merge.py:114-122`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py#L114-L122) |

---

## 3. New Findings Table (P0–P3)

| Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class |
|---|---|---|---|---|---|---|
| *None* | N/A | N/A | No P0, P1, P2, or P3 defects found. | N/A | Reasoned & inspected | N/A |

*Note on P0–P2 blocking threshold:* No blocking defects with a named wrong result exist in Attempt 2. Residual note N1 (final `request_id` referencing local evidence) remains documented as an intentional provenance architecture decision.

---

## 4. In-Depth Technical Verification & Proofs

### 4.1 Proof: Decision 248.1 Escalation is Never Skipped for Liftable Candidates

Decision 248.1 mandates: *"Phase 1 verifies all $n$ candidates locally. Phase 2 escalates at most one candidate: the top-ranked candidate whose local verification failed with a retryable VLM error or returned UNVERIFIABLE, provided it was not already locally violated."*

We prove that [`_fill_can_lift`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1319-L1333) never skips a candidate that Claude could legitimately lift to a pass.

In [`generation_acceptance.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1319-L1333):
```python
def _fill_can_lift(verdict: CandidateVerdict, local: _LocalResult) -> bool:
    return not (
        verdict.status is FinalResultStatus.NOT_COMPLETED
        or verdict.cap_reasons
        or local.identity_failure is not None
        or (verdict.identity is not None and verdict.identity_matches != verdict.identity_total)
    )
```

For a candidate to achieve [`PASSED_AUTOMATED_CHECKS`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1004) under [`judge_candidate`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L996-L1006) and [`_require_complete_pass`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L412-L432):
- **Criterion 1 (No Job Caps):** `cap_reasons` must be empty ([`_require_complete_pass:420`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L420)). `cap_reasons` is an invariant property of the job/pipeline execution; Claude verification cannot alter `cap_reasons`. If `verdict.cap_reasons` is non-empty, the candidate cannot pass. Skipping it is necessary and correct.
- **Criterion 2 (Settled Identity Shortfall):** Reference identity is strictly local ([`_judge_identity:1268`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1268)); Claude evaluates prompt requirements only and does not judge reference identity. If `local.identity_failure is not None` (e.g. `judge_missing` or `judgement_failed`), identity cannot be established. If `verdict.identity is not None and verdict.identity_matches != verdict.identity_total`, the local judge has already settled that reference identity failed. In both cases, [`_require_complete_pass:419`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L419) forbids a pass. Skipping it is necessary and correct.
- **Criterion 3 (Not Locally Violated):** If `verdict.status is FinalResultStatus.NOT_COMPLETED`, the candidate failed a hard check ([`judge_candidate:987-989`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L987-L989)). As proven in Section 4.3 below, under Decision 248.3, Claude cannot upgrade a local violation. Skipping it is necessary and correct.
- **Candidates with Unjudged Identity:** If local verification failed before identity could be evaluated (i.e. `local.report is None`), `_judge_identity` exited early ([`generation_acceptance.py:1272`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1272)), leaving `local.identity = None` and `local.identity_failure = None`. Consequently, `verdict.identity is not None` evaluates to `False`, and `_fill_can_lift` returns `True`. If escalated, [`accept_generation_candidates:1513-1522`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1513-L1522) immediately runs `_judge_identity` once Claude provides the report.

Thus, [`_fill_can_lift`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1319-L1333) never excludes any candidate that could legitimately be lifted to a pass.

---

### 4.2 Proof: Local Failures are Never Hidden from the Failure-Rate Window

The failure-rate window trigger tracks the operational failure rate of the local VLM ([`claude_visual_transport.py:219-236`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/claude_visual_transport.py#L219-L236)).

We inspect all execution branches in [`_escalate`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1335-L1416):

1. **Preflight Failure Only (`not attempted`):**
   `local_failed` returns `None` for admission/preflight errors (e.g. untrusted prompt, invalid format). These are not VLM inference failures. No outcome is recorded. Correct.
2. **Local Pass Exists (`any(item.passed for item in verdicts)`):**
   A candidate passed automated checks locally. The local VLM succeeded in evaluating the job. [`_escalate:1362`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1362) calls `record_local(job_id, failed=False)`. Correct.
3. **No Target / Unliftable / Blocked Reference (`target is None or target.request is None or blocked`):**
   No Claude call can be dispatched. Line 1378 executes:
   ```python
   await escalation.record_local(job_id, failed=any(attempted))
   ```
   If any candidate experienced a local VLM failure (timeout, unavailable, invalid JSON, or `UNVERIFIABLE`), `attempted` contains `True`, so `failed=True` is recorded in `claude_escalation_outcomes`. The local VLM failure is accurately reported to the window ledger.
4. **Window Routed (`window_route(job_id) is not None`):**
   Under Decision 236 F3 and [`ClaudeCallLedger.record_local_outcome`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/claude_call_ledger.py#L562-L565), window-routed jobs record no local outcome to avoid distorting cooldown statistics.
5. **Per-Request Escalation (`not window_routed`):**
   Line 1388 executes:
   ```python
   await escalation.record_local(job_id, failed=True)
   ```
   Even if `escalation.per_request` is disabled, the local failure is persisted before exiting.

Therefore, local VLM failures are never hidden from the window ledger across any execution path.

---

### 4.3 Proof: Violated Requirement is Truly Unliftable Under 248.3

Decision 248.3 establishes that the stricter verdict wins in all disagreements between local and cloud verifiers.

In [`verification_merge.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py#L41-L45):
```python
_REQUIREMENT_RANK = {
    RequirementStatus.SATISFIED: 0,
    RequirementStatus.UNVERIFIABLE: 1,
    RequirementStatus.VIOLATED: 2,
}
```

In [`_choose`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py#L88-L96):
```python
def _choose(local: Any, claude: Any, rank: Mapping[Any, int]) -> tuple[bool, bool, bool]:
    if rank[local] == 1:
        judged = rank[claude] != 1
        return judged, judged, False
    take_claude = rank[claude] > rank[local]
    return take_claude, False, {rank[local], rank[claude]} == {0, 2}
```

Assume local verification produced `RequirementStatus.VIOLATED` (`rank[local] == 2`):
1. `rank[local] == 1` is `False`.
2. `take_claude = rank[claude] > 2` is `False` for any valid `RequirementStatus` because the maximum rank is 2.
3. In [`merge_verification_payloads:144`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py#L144), `chosen = other if take else item` selects `item` (the local `VIOLATED` check).
4. In [`resolve_review:225`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py#L225), `all(item.status is RequirementStatus.SATISFIED for item in checks)` evaluates to `False`. The recommendation cannot become `ACCEPT`.
5. In [`judge_candidate:944-947`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L944-L947), `violated > 0` appends `"mandatory_requirement_failed"` to `hard`, setting `status = FinalResultStatus.NOT_COMPLETED`.
6. In [`_require_complete_pass:418`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L418), `self.violated_count` raises `GenerationAcceptanceError("verdict_pass_incomplete")`.

Hence, a local violation is strictly and mathematically unliftable by Claude.

---

### 4.4 Proof: F2 Outcome Pinning and Mutant RM-A Kill

In Attempt 1, reviewer mutant RM-A substituted `failed=any(attempted)` with `failed=all(attempted)`. It survived because multi-candidate tests asserted only `row[:2]`.

In Attempt 2:
1. In [`test_all_candidates_verify_locally_then_one_claude_call_for_the_top_failing_one:308`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L308):
   Candidates 0 and 1 have `r0: UNCLEAR` (`failed = True`), while candidate 2 has `r0: MISSING` (`failed = False`).
   `attempted = [True, True, False]`.
   `any(attempted)` evaluates to `True` (`1`), whereas `all(attempted)` evaluates to `False` (`0`).
   The assertion `assert outcomes(store) == [(JOB_ID, "verification", 1)]` fails under `all(attempted)`, killing RM-A.
2. In [`test_a_job_with_no_liftable_candidate_records_one_failed_outcome_when_any_failed:359`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L359):
   Candidate 0 has `UNCLEAR` (`True`), candidate 1 has `MISSING` (`False`), with `cap_reasons=("budget_reached",)`.
   `attempted = [True, False]`.
   The assertion `assert outcomes(store) == [(JOB_ID, "verification", 1)]` independently kills RM-A on the unliftable path.

---

### 4.5 Proof: F3 Property Test Coverage and Mutants RM-C / RM-D Kill

In Attempt 1, reviewer mutant RM-C (`and not uncertainties` replaced by `and True`) survived because existing property tests only covered the label contract.

In Attempt 2:
[`test_property_resolve_review_never_lifts_a_rejection_or_an_open_item`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L573-L606) constructs payloads via [`_answer_pool`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L531-L570):
1. **Killing RM-C (Uncertainties):**
   `_answer_pool` explicitly generates `unclear = {**review, "uncertainties": ("the scene is unclear",)}`.
   If RM-C were applied, `unclear` would be upgraded to `accept`. Line 601 asserts:
   ```python
   if chosen == "accept":
       assert not payload.uncertainties
   ```
   This assertion fails because `payload.uncertainties == ["the scene is unclear"]`, killing RM-C.
2. **Killing RM-D (Rejection):**
   `_answer_pool` explicitly generates `reject = {"recommendation": VerificationRecommendation.REJECT}` with all checks `SATISFIED`.
   If RM-D (`drop recommendation is REVIEW`) were applied, `reject` would be upgraded to `accept`. Line 598 asserts:
   ```python
   if "reject" in (local.recommendation.value, claude.recommendation.value):
       assert chosen == "reject"
   ```
   This assertion fails, killing RM-D.

---

### 4.6 Non-Regression Verification: Correction, Cap, Day Share, and Selection Order

1. **Correction Behavior:**
   [`merge_verification_payloads`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py#L113) retains `resolve_review: bool = False` as default. Correction pipeline calls in [`visual_composition.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/visual_composition.py) omit `resolve_review`, preserving exact stricter-recommendation behavior. Zero runtime logic changes were made to [`verification_merge.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py).
2. **Per-Job Cap (3 Calls) & Rolling Daily Share (10 Calls):**
   Both limits are enforced in [`ClaudeCallLedger.reserve_escalation`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/claude_call_ledger.py#L295-L360) under SQLite `BEGIN IMMEDIATE`. When a job has a local pass or no liftable candidates, [`_escalate`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1335-L1416) exits before calling `escalation.verify`. No call reservations are created, preserving both caps.
3. **Selection Order:**
   [`_ordered`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1064-L1069) uses the total order defined in [`_ranking_key`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1037-L1061). Tier 0 (`PASSED_AUTOMATED_CHECKS`) strictly outranks all other tiers. Because a job with any local pass skips escalation entirely, an escalated result can never displace a local pass.

---

## 5. Comprehensive Coverage Table

| Dimension | Primary Sources & Code Locations | Status | Verification Evidence / Catching Test |
|---|---|---|---|
| **1. Local Pass Early Return (F1)** | [`generation_acceptance.py:1359-1363`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1359-L1363) | CLEAN | [`test_a_local_pass_means_no_candidate_needs_claude`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L290-L314)<br>Records `failed=False`; zero Claude calls, zero reservations, zero window routes. |
| **2. Unliftable Candidate Filter** | [`generation_acceptance.py:1319-1333`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1319-L1333) | CLEAN | [`test_a_candidate_no_fill_can_lift_is_not_escalated`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L328-L347)<br>Filters `NOT_COMPLETED`, `cap_reasons`, settled identity failures. |
| **3. Decision 248.3 Stricter Verdict** | [`verification_merge.py:88-97`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py#L88-L97)<br>[`generation_acceptance.py:946-947`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L946-L947) | CLEAN | Proven in Section 4.3.<br>`_choose` preserves local `VIOLATED`, forcing `NOT_COMPLETED`. |
| **4. Failure-Rate Window Accounting** | [`generation_acceptance.py:1378, 1388`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1378) | CLEAN | [`test_a_job_with_no_liftable_candidate_records_one_failed_outcome_when_any_failed`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L349-L360)<br>Local failures recorded accurately even when no call is made. |
| **5. Partial-Failure Test Pinning (F2)** | [`test_generation_verification_escalation.py:308, 359`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L308) | CLEAN | Assertions check full tuples `[(JOB_ID, "verification", 1)]`. Mutant RM-A killed. |
| **6. Hypothesis Property Test (F3)** | [`test_generation_verification_escalation.py:573-606`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L573-L606) | CLEAN | Property test runs over answer pool with `resolve_review=True`. Mutants RM-C and RM-D killed. |
| **7. Correction Behavior Invariance** | [`verification_merge.py:113`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py#L113) | CLEAN | `resolve_review=False` default preserved. Zero runtime changes in correction path. |
| **8. Shared Cap & Day Share Integrity** | [`claude_call_ledger.py:295-360`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/claude_call_ledger.py#L295-L360) | CLEAN | Unescalated paths create no ledger entries. Tested in [`test_a_local_pass_means_no_candidate_needs_claude:311`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L311). |
| **9. Selection Ordering & Tier Preservation** | [`generation_acceptance.py:1037-1061`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1037-L1061) | CLEAN | Total order in `_ranking_key` maintained. Escalated results cannot displace local passes. |
| **10. Automatic References Block Escalation** | [`generation_acceptance.py:1375-1382`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L1375-L1382) | CLEAN | [`test_automatic_references_block_the_escalation_and_the_candidate_stays_unverified`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/tests/unit/test_generation_verification_escalation.py#L713)<br>Exits before window routing; local failure recorded. |
| **11. Disagreement Record Generation Binding** | [`verification_merge.py:332-368`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/verification_merge.py#L332-L368) | CLEAN | Schema `claude-generation-verification-disagreement-v1` omits `source_sha256`. |
| **12. Import Closure & Profile Settings** | [`generation_acceptance.py:79`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_acceptance.py#L79)<br>[`generation_pipeline_runtime.py:607-609`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/src/image_correction/generation_pipeline_runtime.py#L607-L609) | CLEAN | Uses `typing.Protocol` for acceptance driver; lazy runtime imports. Hash scope tests untouched. |

---

## 6. Audit & Compliance Statement

1. **Workspace Boundary:** All file inspections and edits were conducted strictly within `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\agy-work\genverifyesc-a2-review-g`.
2. **Secrets Protection:** No paths in `.secrets/` were accessed, read, or cited.
3. **Read Denials:** Zero read denials encountered across the 9 inspected files.
4. **Command Execution:** In compliance with task instructions, no shell commands were executed.
5. **Clean Exit:** No subagents, child processes, background workers, or sockets were spawned or left running.
6. **Final File Modified:** Only [`out/review.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/genverifyesc-a2-review-g/out/review.md) was modified.

---
**Final Recommendation:** Approve R3-GEN-VERIFY-ESC attempt 2 for integration. All findings from attempt 1 are verified as fixed and tested.
