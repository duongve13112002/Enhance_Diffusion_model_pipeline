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
