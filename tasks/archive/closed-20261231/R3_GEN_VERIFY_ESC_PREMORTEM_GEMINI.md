> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem: R3-GEN-VERIFY-ESC (Claude Haiku 5.5 Verification Escalation for Generation)

**Document:** `out/premortem.md`  
**Author:** Pre-mortem author (Gemini, effort high)  
**Task:** `R3-GEN-VERIFY-ESC` (Wave 4 / Wave 5 high-risk integration)  
**Date:** 2026-10-10  
**Status:** Pre-implementation design and vulnerability analysis  
**Primary Sources Examined:**
- `notes/R3_GEN_PIPELINE_TASK.md` (attempt 1 & attempt 2 reports, F4 finding)
- `src/image_correction/generation_acceptance.py` (`judge_candidate`, `accept_generation_candidates`, `CandidateVerdict`)
- `src/image_correction/generation_pipeline.py` (`GenerationPipelineService`, `_terminal_for_verdict`, `_Facts`)
- `src/image_correction/generation_pipeline_runtime.py` (`ProductionGenerationStages`, `build_production_stages`)
- `src/image_correction/verification_merge.py` (`merge_verification_payloads`, `write_disagreement_records`)
- `src/image_correction/config.py` (`_validate_generation_pipeline_enabled`, `GENERATION_VERIFICATION_ESCALATION_UNSUPPORTED`)
- `src/image_correction/claude_escalation.py` (`ClaudeEscalationController`, `escalation_call_id`)
- `src/image_correction/claude_settings.py` (`ClaudeEscalationSettings`, `ClaudeEscalationBudget`)
- `src/image_correction/claude_call_ledger.py` (`ClaudeCallLedger`, `reserve_escalation`, `_SPEND_STATES`)
- `src/image_correction/claude_visual_transport.py` (`ClaudeVisualVerifierTransport`, `ClaudeVisualEscalation`)
- `src/image_correction/visual_verifier.py` (`GenerationVerificationProvenance`, `GenerationVerificationReport`, `GenerationVerificationRequest`)
- `src/image_correction/verification_contracts.py` (`VerificationPayload`, `VerificationProvenance`, `VerificationEscalation`, `verification_trust`)

---

## 1. Fail-Closed Allowlist Invariant for Merging a Claude Generation Verdict

### 1.1 Core Invariant Definition
Merging an escalated Claude Haiku 5.5 verification report into a candidate verdict in image generation MUST be strictly fail-closed. No merged verdict can result in `PASSED_AUTOMATED_CHECKS` unless an exhaustive, positive proof of allowlisted facts holds. Any deviation, omission, mismatch, or unrecognized state MUST demote the candidate to a non-pass state (`COMPLETED_UNVERIFIED`, `NEEDS_REVIEW`, or `NOT_COMPLETED`) or raise `GenerationAcceptanceError` when evidence bindings are violated.

The invariant consists of four pillars:
1. **Cryptographic Identity and Parameter Binding**: Total mutual binding across candidate image bytes, prompt, requirement ledger, reference set, planner provenance, and request IDs.
2. **Dual-Verifier Trust Invariant ("Trust Needs Both")**: Both the local verifier (Qwen) and the escalated verifier (Claude) must independently satisfy the configured independence policy relative to the planner.
3. **Monotonic Stricter-Verdict Precedence ("Claude Never Upgrades a Local FAIL")**: The merge operation is monotonically non-forgiving. Claude can only fill checks that the local verifier evaluated as `UNVERIFIABLE`. If the local verifier marked a check as `VIOLATED`, that failure is immutable. A conflict between a local `SATISFIED` and a Claude `VIOLATED` (or vice versa) is a hard disagreement, merges as `VIOLATED`, and is durably recorded for PM review.
4. **Semantic Integrity vs. Schema Validity ("Schema Validity is Not Correctness")**: Validating a Claude response against the `VerificationPayload` JSON schema proves only structural conformance. It does NOT prove semantic correctness, obligation coverage, negation satisfaction, count accuracy, or absence of new issues.

```
+---------------------------------------------------------------------------------------------------+
|                                  FAIL-CLOSED MERGE ALLOWLIST GATE                                  |
+---------------------------------------------------------------------------------------------------+
|  1. Candidate Digest Binding:                                                                     |
|     sha256(candidate.bytes) == candidate.descriptor.sha256 == candidate.expected_sha256          |
|                             == local_report.provenance.candidate_sha256                           |
|                             == claude_report.provenance.candidate_sha256                          |
|                                                                                                   |
|  2. Prompt Binding:                                                                               |
|     generation_prompt_sha256(prompt) == ledger.original_prompt_sha256                             |
|                                     == local_report.provenance.original_prompt_sha256             |
|                                     == claude_report.provenance.original_prompt_sha256            |
|                                                                                                   |
|  3. Requirements Ledger Binding:                                                                  |
|     ledger_requirements_sha256(ledger) == local_report.provenance.requirements_sha256              |
|                                       == claude_report.provenance.requirements_sha256             |
|     AND is_trusted_generation_ledger(ledger) == True                                              |
|     AND ledger.enhanced_prompt_id is None                                                         |
|                                                                                                   |
|  4. References Binding:                                                                           |
|     references_sha256(references) == local_report.provenance.references_sha256                     |
|                                   == claude_report.provenance.references_sha256                    |
|                                                                                                   |
|  5. Dual Trust Invariant:                                                                         |
|     local_provenance.is_trusted_verifier == True                                                  |
|     AND claude_provenance.is_trusted_verifier == True                                             |
|                                                                                                   |
|  6. Check Merge Monotonicity:                                                                     |
|     status_rank = {SATISFIED: 0, UNVERIFIABLE: 1, VIOLATED: 2}                                    |
|     merged_status = max(local_status, claude_status)  [if local != UNVERIFIABLE]                  |
|     merged_status = claude_status                     [if local == UNVERIFIABLE]                  |
|     if {local_status, claude_status} == {SATISFIED, VIOLATED}:                                    |
|         merged_status = VIOLATED                                                                  |
|         record_durable_disagreement()                                                             |
|                                                                                                   |
|  7. Pass Allowlist Rule:                                                                          |
|     PASSED_AUTOMATED_CHECKS iff:                                                                  |
|       - mandatory_satisfied == mandatory_total                                                    |
|       - unverifiable_count == 0                                                                   |
|       - violated_count == 0                                                                       |
|       - identity_matches == identity_total (from local judge_reference_identity)                  |
|       - len(disagreements) == 0                                                                   |
|       - len(new_issues) == 0                                                                      |
|       - len(uncertainties) == 0                                                                   |
|       - recommendation == ACCEPT                                                                  |
|       - len(job_caps) == 0                                                                        |
+---------------------------------------------------------------------------------------------------+
```

### 1.2 Mathematical and Contractual Specifications

#### 1. Identity and Binding
- **Candidate Byte Invariant**:
  $$\text{SHA256}(\text{bytes}) = \text{descriptor.sha256} = \text{expected\_sha256} = P_{\text{local}}.\text{candidate\_sha256} = P_{\text{claude}}.\text{candidate\_sha256}$$
  If any equality fails, `GenerationAcceptanceError("candidate_bytes_changed")` or `GenerationAcceptanceError("verification_binding_mismatch")` MUST be raised immediately. No verdict can be constructed.
- **Original Prompt Invariant**:
  Both verifiers must be dispatched with the exact prompt from the original request. The digest derived via `generation_prompt_sha256(original_prompt)` must equal `ledger.original_prompt_sha256`, $P_{\text{local}}.\text{original\_prompt\_sha256}$, and $P_{\text{claude}}.\text{original\_prompt\_sha256}$. Enhanced prompts or rewritten instructions must never be substituted into verification inputs.
- **Ledger and Requirements Invariant**:
  Requirements input rows are derived strictly from the trusted original ledger using `_ledger_rows(ledger)`:
  $$\text{rows} = \big( (r.\text{id}, r.\text{kind}, \text{\_requirement\_label}(r.\text{text}, r.\text{depends\_on}, \dots)) \mid r \in \text{ledger.requirements} \big)$$
  Both verifiers must be verified against `ledger_requirements_sha256(ledger)`. A report claiming coverage over any other set of rows or modified wording produces a digest mismatch and is rejected.
- **References Digest Invariant**:
  When retrieved references exist, the digest $\text{references\_sha256}(\text{references})$ binds the exact sequence of `(keyword_id, image.descriptor.sha256, role_description, requirement_ids)`. Both $P_{\text{local}}.\text{references\_sha256}$ and $P_{\text{claude}}.\text{references\_sha256}$ must equal this precomputed digest.
- **Planner Identity Invariant**:
  Both $P_{\text{local}}$ and $P_{\text{claude}}$ must record the exact `planner_provider_id` and `planner_model_id` of the succeeded planner attempt from `ledger.planner_attempts`.
- **Request ID Separation Invariant**:
  The candidate request ID is $R_{\text{local}} = \text{candidate\_request\_id}(job\_id, c) = \text{f"{job\_id}-c\{c\}"}$.
  The Claude escalation request ID must be uniquely and deterministically derived, e.g.:
  $$R_{\text{claude}} = \text{escalation\_call\_id}("claude-escalation-verify", job\_id, R_{\text{local}})$$
  $R_{\text{claude}} \neq R_{\text{local}}$ is mandatory so that raw responses from local Qwen and cloud Claude reside in the evidence store without collision or overwrite.

#### 2. Dual-Verifier Trust Invariant ("Trust Needs Both")
Under `src/image_correction/verification_contracts.py` (lines 504–512), verifier trustworthiness is defined by:
```python
@property
def is_trusted_verifier(self) -> bool:
    if self.evidence_source is VerificationEvidenceSource.LUNA_AGENT_SIMULATION:
        return False
    local = None if self.escalation is None else self.escalation.local_provenance
    if local is not None and not local.is_trusted_verifier:
        return False
    return verification_trust(self.relation, self.independence_scope)
```
In generation verification escalation:
- $P_{\text{claude}}.\text{relation} = \text{verification\_relation}(\text{planner\_provider}, \text{planner\_model}, \text{"claude-api"}, \text{claude\_model})$.
- $P_{\text{local}}.\text{relation} = \text{verification\_relation}(\text{planner\_provider}, \text{planner\_model}, \text{"qwen"}, \text{qwen\_model})$.
- If the configured `independence_scope` is `provider` and the planner is Claude, $P_{\text{claude}}.\text{relation} = \text{"same\_provider\_different\_model"}$, which fails `verification_trust` ($\text{relation} \neq \text{"different\_provider"}$).
- If local Qwen is untrusted, or if Claude is untrusted under the selected independence scope, the merged provenance has `is_trusted_verifier == False`. In `judge_candidate` (lines 421–424, 949–951), this appends `visual_evidence_not_trusted` to soft reasons, forcing status to `NEEDS_REVIEW` and strictly prohibiting `PASSED_AUTOMATED_CHECKS`.

#### 3. Stricter-Verdict Precedence ("Claude Never Upgrades a Local FAIL")
Per `src/image_correction/verification_merge.py` (lines 39–59, 86–95), check status rank is strictly ordered:
$$\text{Rank}(\text{SATISFIED}) = 0 < \text{Rank}(\text{UNVERIFIABLE}) = 1 < \text{Rank}(\text{VIOLATED}) = 2$$
The selection rule $\text{\_choose}(\text{local}, \text{claude}, \text{rank})$ operates as follows:
- **Local is UNVERIFIABLE ($\text{Rank} = 1$)**: Claude is authorized to fill the check.
  - If Claude returns `SATISFIED`, merged status becomes `SATISFIED`.
  - If Claude returns `VIOLATED`, merged status becomes `VIOLATED`.
  - If Claude returns `UNVERIFIABLE`, merged status remains `UNVERIFIABLE`.
- **Local is VIOLATED ($\text{Rank} = 2$)**:
  - If Claude returns `VIOLATED`, merged status is `VIOLATED`.
  - If Claude returns `SATISFIED`, this is a **Disagreement** ($\{0, 2\}$). Merged status is `VIOLATED` (stricter wins). Claude CANNOT upgrade the check. A durable disagreement record is generated.
  - If Claude returns `UNVERIFIABLE`, local was already evaluated; stricter wins ($\text{VIOLATED}$).
- **Local is SATISFIED ($\text{Rank} = 0$)**:
  - If Claude returns `SATISFIED`, merged status is `SATISFIED`.
  - If Claude returns `VIOLATED`, this is a **Disagreement** ($\{0, 2\}$). Merged status is `VIOLATED` (stricter wins). A durable disagreement record is generated.
  - If Claude returns `UNVERIFIABLE`, local stands ($\text{SATISFIED}$).

#### 4. Schema Validity is Not Correctness
A raw Claude response parsing cleanly into a `VerificationPayload` Pydantic model proves only that the response is well-formed JSON matching the `0.5` schema. The fail-closed gate requires semantic verification:
- `set(check.requirement_id for check in checks) == set(ledger.requirements)`
- No preservation checks exist (`len(payload.preservation_checks) == 0`).
- No new blocking or non-blocking issues exist (`len(payload.new_issues) == 0`).
- No verifier uncertainties remain (`len(payload.uncertainties) == 0`).
- Recommendation is strictly `VerificationRecommendation.ACCEPT`.
- Reference identity confirmed count equals total references (`identity_matches == identity_total`).
- Job caps set is empty (`len(job_caps) == 0`).

---

## 2. Attack Catalogue by Class

| # | Class | Scenario | Wrong Result | Catching Test |
|---|---|---|---|---|
| **1.1** | **Identity & Binding** | **Cross-candidate report swap in multi-candidate run ($n=4$):**<br>Candidate 0 has local unverifiable check. Candidate 1 also escalates. Due to an asynchronous race or incorrect closure binding, Candidate 1's Claude response is merged into Candidate 0's report. | Candidate 0 passes based on Candidate 1's visual features; byte mismatch between Candidate 0 and the verification report is undetected. | `test_candidate_byte_binding_mismatch_fails_closed`<br>Construct a merged report whose `provenance.candidate_sha256` equals Candidate 1's digest, but pass it to `judge_candidate` for Candidate 0. Assert `GenerationAcceptanceError("verification_binding_mismatch")` is raised and no verdict is returned. |
| **1.2** | **Identity & Binding** | **Enhanced prompt substitution in verification request:**<br>The VLM enhanced the prompt. The escalation builder mistakenly passes `enhanced_prompt` instead of `original_prompt` into Claude's `GenerationVerificationRequest`. | Claude evaluates details introduced by the enhancer rather than user requirements, violating R-009 / R-187. | `test_escalation_request_rejects_enhanced_prompt`<br>Pass an `original_prompt` to `build_generation_verification_request` that does not match `ledger.original_prompt_sha256`. Assert `GenerationAcceptanceError("original_prompt_ledger_mismatch")`. Assert Claude request builder verifies `generation_prompt_sha256(prompt) == ledger.original_prompt_sha256`. |
| **1.3** | **Identity & Binding** | **Reference set tampering between local and cloud calls:**<br>Reference images or requirement assignments are permuted or altered between the local Qwen call and the Claude escalation call. | Discrepant reference sets judged; composite provenance falsely claims unified verification of references. | `test_escalated_references_sha256_mismatch`<br>Modify one reference keyword ID or image hash in the Claude request. Assert that `judge_candidate` detects `provenance.references_sha256 != references_digest` and raises `GenerationAcceptanceError("verification_requirement_binding_mismatch")`. |
| **1.4** | **Identity & Binding** | **Planner model identity spoofing in escalation provenance:**<br>The Claude escalation report records `planner_provider_id: "external"` to forge `different_provider` relation and bypass independence checks. | False claim of independence; collusion between planner and verifier passes undetected. | `test_escalation_provenance_rejects_altered_planner_identity`<br>Feed Claude provenance with `planner_model_id != local_report.provenance.planner_model_id`. Assert `VerificationMergeError` or Pydantic validation error `"a merged verification binds both verifiers to the same inputs"`. |
| **2.1** | **Negation & Counts** | **Claude negation misunderstanding ("no sunglasses on the dog"):**<br>Requirement is `negation`. Local Qwen marked `UNVERIFIABLE` ("cannot verify if reflection is glasses"). Claude returns `SATISFIED` with evidence: *"The dog is wearing sunglasses as requested."* | Claude confuses presence with satisfaction of a negative requirement, upgrading a visual defect to a pass. | `test_negation_contradiction_between_evidence_and_status`<br>Provide synthetic verifier double where status is `SATISFIED` on a negative check but evidence confirms the forbidden item. Ensure integration tests verify that if local verifier detected `VIOLATED`, Claude's `SATISFIED` is caught as a disagreement, merged as `VIOLATED`, and candidate ends `NOT_COMPLETED`. |
| **2.2** | **Negation & Counts** | **Count requirement disagreement ("exactly three red cars"):**<br>Local Qwen counted 2 cars and marked check `VIOLATED`. Cloud escalation is dispatched and Claude claims 3 cars, marking `SATISFIED`. | Claude upgrades a local `VIOLATED` to `SATISFIED`, allowing an image with incorrect object counts to pass. | `test_claude_cannot_upgrade_local_violated_count`<br>Create local check with `RequirementStatus.VIOLATED` and Claude check with `RequirementStatus.SATISFIED`. Assert `merge_verification_payloads` produces `status == VIOLATED`, registers check in `disagreements`, and candidate verdict is `NOT_COMPLETED` with reason `mandatory_requirement_failed`. |
| **2.3** | **Negation & Counts** | **Hallucinated requirement ID in Claude JSON:**<br>Claude returns a check with an invented requirement ID `req-count-hallucinated` not in the frozen ledger, or omits a frozen requirement. | Incomplete requirement coverage or unvalidated checks polluting acceptance evidence. | `test_unvalidated_requirement_ids_rejected`<br>Pass Claude payload with an extra requirement ID into `VerificationPayload.validate_payload(..., context=context)`. Assert `ValueError("new issues may reference only frozen requirement IDs")` or `"verification must cover every frozen requirement ID exactly once"`. |
| **3.1** | **Budgets & Caps** | **Job 3-call cap exhaustion across planner, enhancer, and verification:**<br>Job uses 1 call for planner escalation, 1 call for prompt enhancement. Candidate 0 verification uses 1 call (total 3). Candidate 1 verification attempts escalation. | Candidate 1 initiates a 4th Claude call, violating the strict 3-call ceiling (decision 245b), or an unhandled exception crashes the job. | `test_shared_three_call_job_cap_enforced_across_all_roles`<br>Simulate planner escalation (call 1) and enhancer escalation (call 2). Candidate 0 escalates (call 3). When Candidate 1 attempts escalation, assert `ClaudeBudgetExhaustedError` is raised in `reserve_escalation`. Assert acceptance catches it as `verification_failed_budget_exhausted` and candidate finishes `COMPLETED_UNVERIFIED` without crashing. |
| **3.2** | **Budgets & Caps** | **Per-profile rolling 24h day share 10 exhaustion:**<br>Previous generation and correction jobs over the past 24 hours have used 10 escalation calls. Current job attempts verification escalation on Candidate 0. | Escalation call executes, exceeding the daily quota of 10 calls (decision 241). | `test_per_profile_day_share_10_strictly_enforced`<br>Seed the `claude_call_reservations` SQLite table with 10 rows in `_SPEND_STATES` within `CLAUDE_ESCALATION_DAY_SECONDS`. Dispatch generation verification escalation. Assert `reserve_escalation` raises `ClaudeBudgetExhaustedError`. Assert job completes as `COMPLETED_UNVERIFIED`. |
| **3.3** | **Budgets & Caps** | **Crash during in-flight call counts toward day share:**<br>Candidate verification call transitions to `dispatch_started`. The host process is killed abruptly. A new process starts immediately. | The crashed call's reservation is ignored or deleted, allowing subsequent calls to violate the rolling 24h cap. | `test_inflight_crash_reservation_counts_in_day_share`<br>Insert a row with `state='dispatch_started'`, `purpose='escalation'`, and `reserved_at=now`. Attempt to reserve 10 calls on a clean instance with `max_calls_per_day: 10`. Assert that only 9 reservations succeed and the 10th raises `ClaudeBudgetExhaustedError` (decision 246b). |
| **3.4** | **Budgets & Caps** | **API error ceiling stop triggered across workers:**<br>Anthropic API returns repeated HTTP 500/529 errors. Multiple concurrent candidate escalations encounter errors. | Workers continue hammering the failing cloud API, exceeding `max_api_errors`. | `test_api_error_ceiling_blocks_further_dispatches`<br>Seed `claude_call_reservations` with `max_api_errors` rows in `_ERROR_HELD_STATES`. Assert subsequent `reserve_escalation` calls immediately fail with `ClaudeBudgetExhaustedError` without making network calls. |
| **4.1** | **Concurrency & Selection** | **Race condition on remaining job budget between parallel candidates:**<br>With 1 call remaining in the job's 3-call cap, Candidate 0 and Candidate 1 both trigger verification escalation concurrently across worker threads. | Both candidates obtain reservations simultaneously due to read-modify-write race, producing 4 total calls for the job. | `test_concurrent_candidate_escalations_serialized_by_sqlite`<br>Execute concurrent `reserve_escalation` calls from two separate threads for the same `job_id` with 1 remaining slot. Assert that SQLite `BEGIN IMMEDIATE` guarantees exactly one caller succeeds and the second receives `ClaudeBudgetExhaustedError`. |
| **4.2** | **Concurrency & Selection** | **Ranking distortion between escalated and unescalated candidates:**<br>Candidate 0 escalates and passes (`PASSED`). Candidate 1 was blocked by cap exhaustion (`COMPLETED_UNVERIFIED`) but has higher DINO cosine similarity to references. | Selection algorithm picks Candidate 1 over Candidate 0 because of higher DINO score, ignoring verdict tiers. | `test_selection_prioritizes_passed_tier_over_dino_metric`<br>Rank Candidate 0 (`tier: PASSED`, DINO mean: 0.70) against Candidate 1 (`tier: UNVERIFIED`, DINO mean: 0.95). Assert `rank_candidates` places Candidate 0 at index 0 (`result.best == candidate_0`). |
| **4.3** | **Concurrency & Selection** | **Best-of-$n$ selection under mixed escalation outcomes:**<br>Candidate 0: local `VIOLATED`. Candidate 1: escalated `PASSED`. Candidate 2: escalated `COMPLETED_UNVERIFIED`. Candidate 3: local `NEEDS_REVIEW`. | Wrong candidate selected or multiple automatic passes miscounted. | `test_best_of_n_selection_picks_sole_escalated_pass`<br>Submit 4 candidates with the above verdicts to `rank_candidates`. Assert `result.automatic_passes == (1,)` and `select_candidate(result).verdict.candidate_index == 1`. |
| **5.1** | **Disagreement Records** | **Missing source image in generation disagreement record:**<br>Correction's `DisagreementBinding` expects `source_sha256`. Generation has no source image. Passing an empty string or dummy hash causes collisions or crashes. | Crash during record writing or invalid content-addressed filename generation. | `test_generation_disagreement_record_omits_source_sha256`<br>Trigger a disagreement on a generation candidate check. Assert disagreement record schema is `generation-claude-verification-disagreement-v1`, contains `candidate_sha256` and `ledger_sha256`, and names no source image. |
| **5.2** | **Disagreement Records** | **Disagreement directory path traversal attack:**<br>Configured `claude.escalation.disagreement_directory` or a crafted job ID attempts path traversal (`../`). | Disagreement JSON records written outside the approved `<project_root>/runs` tree. | `test_disagreement_record_writer_enforces_runs_containment`<br>Attempt to configure `disagreement_directory` outside `runs/`. Assert `ConfigurationError` at load. In `write_disagreement_records`, assert `paths.resolve(..., approved_directories={"runs"})` is invoked. |
| **5.3** | **Disagreement Records** | **Disagreement record write failure leaves open state:**<br>Disk full or permission error prevents writing the disagreement JSON file to `runs/`. | Disagreement is swallowed; job completes without durable PM review record. | `test_disagreement_record_write_failure_fails_closed`<br>Simulate `OSError` during `write_disagreement_records`. Assert `VisualVerifierError("visual_escalation_merge_refused")` is raised, merged verdict is discarded, and candidate remains in local non-pass state. |
| **6.1** | **Failure Paths** | **Stage overrun vs. outer job deadline on hanging Claude call:**<br>Generation verification stage deadline is 30s; Claude client HTTP timeout is 60s. Claude network socket hangs. | Worker hangs for 60s, exceeding the verification stage deadline and starving subsequent pipeline stages. | `test_verification_stage_overrun_cancels_claude_call`<br>Mock Claude call hanging indefinitely. Assert `_within_stage` raises `_StageOverrunError("verification")` at 30s. Pipeline catches overrun, sets cap `verification_timeout`, demotes candidate to `COMPLETED_UNVERIFIED`, releases slots, and never completes as a pass. |
| **6.2** | **Failure Paths** | **Claude safety refusal (`finish_reason: "refusal"`):**<br>Prompt triggers Anthropic safety filters. Claude returns HTTP 200 with `finish_reason: "refusal"` and empty message content. | Pipeline crashes on JSON parsing or interprets empty output as a pass. | `test_claude_refusal_handled_as_unverified`<br>Mock Claude response with `finish_reason: "refusal"`. Assert `ClaudeStageClient` raises `ClaudeHttp200Error` or `VisualVerifierError("visual_verifier_refused")`. Candidate receives reason `verification_failed_visual_verifier_refused` and ends `COMPLETED_UNVERIFIED`. |
| **6.3** | **Failure Paths** | **Malformed or truncated JSON payload:**<br>Claude output truncates at token limit (`finish_reason: "max_tokens"`) or emits unparseable JSON. | Unhandled parser exception crashes the orchestrator. | `test_malformed_claude_json_fails_closed_per_candidate`<br>Mock Claude returning truncated JSON. Assert `VisualVerifierError("visual_json_invalid")` is raised, candidate verdict records `verification_failed_visual_json_invalid`, and sibling candidates continue unaffected. |
| **6.4** | **Failure Paths** | **HTTP 429 Rate Limit / Quota Exceeded:**<br>Claude returns HTTP 429 Too Many Requests. | Orchestrator crashes or leaks unrecorded in-flight state. | `test_http_429_settled_in_ledger_as_api_error`<br>Mock HTTP 429. Assert ledger records `state='api_error'`, error count increments, and candidate ends `COMPLETED_UNVERIFIED`. |
| **6.5** | **Failure Paths** | **Network connection dropped before response headers:**<br>Connection reset by peer before any HTTP status line arrives. | Call state misclassified as API error instead of no-response. | `test_network_drop_settled_as_no_response`<br>Simulate socket reset. Assert ledger settles reservation as `state='no_response'`, which does not increment `max_api_errors`. |
| **7.1** | **Privacy & Rights** | **Cloud transmission with `policy.allow_cloud: false`:**<br>Profile or submission sets `allow_cloud: false`. Escalation logic attempts to call Claude. | Candidate images uploaded to cloud provider in violation of user policy. | `test_cloud_disallowed_blocks_verification_escalation`<br>Set `submission.allow_cloud = False`. Dispatch `accept_generation_candidates`. Assert `build_generation_verification_request` sets `allow_cloud=False`. Assert `ClaudeVisualVerifierTransport` raises `ValueError("Request policy forbids cloud verification")` before network dispatch. |
| **7.2** | **Privacy & Rights** | **Guarded automatic reference images sent to Claude:**<br>Reference set contains an `AutomaticReferenceImage` without explicit cloud release authorization. | Proprietary/restricted reference assets leaked to Anthropic API. | `test_guarded_automatic_reference_refuses_claude_transport`<br>Pass `AutomaticReferenceImage` in references to `ClaudeVisualVerifierTransport`. Assert transport raises `ValueError("Claude automatic-reference transport is unsupported")` rather than accessing `.data`. |
| **7.3** | **Privacy & Rights** | **Spatial EXIF and non-canonical metadata in candidate image:**<br>Candidate image bytes contain non-canonical EXIF orientation or GPS metadata. | Leakage of private metadata or orientation ambiguity during cloud inspection. | `test_candidate_spatial_exif_refused_before_cloud_dispatch`<br>Inject EXIF orientation tag into candidate PNG/JPEG bytes. Assert `refuse_noncanonical_spatial_exif` blocks transport dispatch with `ClaudeSpatialEvidenceError`. |
| **8.1** | **Unicode Prompts** | **Multibyte UTF-8, emojis, and right-to-left scripts in prompt:**<br>Original prompt contains Vietnamese (*"Nối vào sinh ảnh"*), CJK, Arabic, and emojis. | Character-vs-byte count errors in length bounds, or SHA-256 digest divergence across JSON serializers. | `test_multibyte_unicode_prompt_binding_integrity`<br>Execute pipeline with prompt `"Nối vào sinh ảnh 🎨 - 100% chính xác"`. Assert `generation_prompt_sha256` computed from UTF-8 bytes strictly matches across ledger, local provenance, Claude provenance, and CandidateVerdict. |
| **8.2** | **Unicode Prompts** | **Unicode normalization divergence (NFC vs. NFD):**<br>Caller supplies composed NFC text; Claude echoes decomposed NFD text. | Verification fails if digest is recomputed from Claude's output instead of trusted ledger. | `test_prompt_digest_never_read_from_verifier_output`<br>Ensure verifier echo is ignored; prompt digest in `GenerationVerificationProvenance` is strictly assigned from `ledger.original_prompt_sha256`. |
| **8.3** | **Unicode Prompts** | **Lone surrogates and NUL byte injection:**<br>Malicious prompt contains `\x00` or unpaired surrogate `\ud800`. | CPython crash in SQLite driver or JSON parser failure. | `test_prompt_sanitization_refuses_surrogates_and_nul`<br>Assert `_text_refusal` in `generation_pipeline.py` rejects lone surrogates with `GenerationPipelineError("prompt_invalid")`. |

---

## 3. Smallest Design Reusing `verification_merge` Where Sound and Accounting for Generation Differences

### 3.1 Architectural Synthesis and Separation of Concerns

```
                                  +-------------------------------------------------------+
                                  |                 StageContext (job_id)                 |
                                  |  - shared escalation_job_id = job_id                  |
                                  |  - shared 3-call Claude cap across all roles          |
                                  +-------------------------------------------------------+
                                                              |
                  +-------------------------------------------+-------------------------------------------+
                  |                                           |                                           |
                  v                                           v                                           v
      +-----------------------+                   +-----------------------+                   +-----------------------+
      |   Planner Escalation  |                   |  Enhancement Escal.   |                   | Verification Escal.   |
      |   (role: planner)     |                   |  (role: prompt_enh.)  |                   | (role: verification)  |
      +-----------------------+                   +-----------------------+                   +-----------------------+
                  |                                           |                                           |
                  +-------------------------------------------+-------------------------------------------+
                                                              |
                                                              v
                                          +---------------------------------------+
                                          |          ClaudeCallLedger             |
                                          |  - reserve_escalation(role, job_id)   |
                                          |  - per-job cap <= 3                   |
                                          |  - rolling 24h day-share <= 10        |
                                          |  - in-flight crash counts in spend    |
                                          +---------------------------------------+
                                                              |
                                                              v
+-----------------------------------------------------------------------------------------------------------------------------------+
| GENERATION VERIFICATION ESCALATION PIPELINE (Per Candidate c in 0..n-1)                                                           |
+-----------------------------------------------------------------------------------------------------------------------------------+
|                                                                                                                                   |
|  1. Local Verification:                                                                                                           |
|     local_report = await verifier.verify_generation_live(request, deadline)                                                       |
|                                                                                                                                   |
|  2. Escalation Trigger Qualification:                                                                                             |
|     needs_escalation = (local_failed_with_retryable_error OR has_unverifiable_checks(local_report))                                 |
|     is_admitted = (policy.allow_cloud AND claude.escalation.allows("verification") AND submission.allow_cloud)                    |
|                                                                                                                                   |
|  3. Cloud Dispatch (if triggered and admitted):                                                                                   |
|     claude_report = await claude_verifier.verify_generation_live(claude_request, deadline)                                        |
|                                                                                                                                   |
|  4. Merge Step (SOUND REUSE of verification_merge.py):                                                                             |
|     merged_merge = merge_verification_payloads(local_report.payload, claude_report.payload, context=validation_context)           |
|                                                                                                                                   |
|  5. Durable Disagreements Recording (GENERATION-SPECIFIC DIFFERENCE):                                                             |
|     if merged_merge.disagreements:                                                                                                |
|         write_generation_disagreement_records(                                                                                    |
|             paths, disagreement_directory,                                                                                        |
|             GenerationDisagreementBinding(job_id, candidate_index, candidate_sha256, ledger_sha256, ...),                        |
|             merged_merge.disagreements                                                                                            |
|         )                                                                                                                         |
|                                                                                                                                   |
|  6. Provenance Assembly & Acceptance Gate:                                                                                        |
|     provenance = GenerationVerificationProvenance(                                                                                |
|         verifier_provider_id="claude-api",                                                                                        |
|         escalation=GenerationVerificationEscalation(local_outcome, claude_filled, disagreements, ...),                            |
|         ...                                                                                                                       |
|     )                                                                                                                             |
|     verdict = judge_candidate(report=GenerationVerificationReport(payload=merged_merge.payload, provenance=provenance), ...)      |
+-----------------------------------------------------------------------------------------------------------------------------------+
```

### 3.2 What is Sound to Reuse Verbatim

1. **`merge_verification_payloads` from `src/image_correction/verification_merge.py`**:
   - The requirement check merging logic (`checks`), rank hierarchy (`_REQUIREMENT_RANK`), stricter-verdict selection (`_choose`), filled tracking (`claude_filled`), uncertainty pruning (`resolved = {unverified_check_uncertainty(...)}`), new issues union, and recommendation ranking (`_RECOMMENDATION_RANK`) are 100% sound for generation requirements.
   - In generation, `preservation_checks` in both local and Claude payloads are empty (`()`). `merge_verification_payloads` handles empty preservation checks seamlessly:
     ```python
     claude_preservations = {item.preservation_id: item for item in claude.preservation_checks} # empty dict
     preservation_checks = [] # stays empty
     ```
   - In generation, `structural_comparison` is `None` on both payloads. `merge_verification_payloads` checks:
     ```python
     if local.structural_comparison is not None or claude.structural_comparison is not None:
     ```
     This block is entirely bypassed, leaving `structure = None`.
   - Therefore, `merge_verification_payloads` can be reused directly without modifying its core payload loop!

2. **`ClaudeCallLedger` and `ClaudeEscalationController`**:
   - `reserve_escalation`, `dispatch`, `settle`, and `window_route` are completely agnostic to whether the workload is correction or generation.
   - Passing `role="verification"` and `job_id=context.job_id` guarantees that the 3-call job cap is shared across planner, enhancer, and all generation candidate verifications.
   - Rolling 24-hour day share (10 calls) and crash protection (`_SPEND_STATES`) are preserved automatically.

### 3.3 Where Generation Differs and the Minimal Adaptations Required

#### 1. Disagreement Binding Schema
In `src/image_correction/verification_merge.py` (lines 230–242), `DisagreementBinding` has:
```python
@dataclass(frozen=True, slots=True)
class DisagreementBinding:
    job_id: str
    trigger: str
    source_sha256: str          # <--- DOES NOT EXIST IN GENERATION
    candidate_sha256: str
    local_evidence_request_id: str
    claude_evidence_request_id: str
    local_verifier: tuple[str, str]
    claude_verifier: tuple[str, str]
```
**Adaptation**: Introduce `GenerationDisagreementBinding` (or make `source_sha256: str | None = None` in `DisagreementBinding`). For generation:
```python
@dataclass(frozen=True, slots=True)
class GenerationDisagreementBinding:
    job_id: str
    candidate_index: int
    trigger: str
    candidate_sha256: str
    ledger_sha256: str
    requirements_sha256: str
    local_evidence_request_id: str
    claude_evidence_request_id: str
    local_verifier: tuple[str, str]
    claude_verifier: tuple[str, str]
```
The durable record written to `runs/` uses schema version:
`"schema_version": "claude-generation-verification-disagreement-v1"`.
The content-addressed filename incorporates `candidate_index`:
`name = sha256(json.dumps([job_id, candidate_index, claude_evidence_request_id, check_kind, check_id]))`.

#### 2. Provenance Type Extension in `visual_verifier.py`
In `src/image_correction/visual_verifier.py` (line 375), `GenerationVerificationProvenance` is currently restricted to:
```python
verifier_provider_id: Literal["qwen"]
```
and lacks an `escalation` field.
**Adaptation**:
- Extend `verifier_provider_id`: `Literal["qwen", "claude-api"]`.
- Add `verifier_runtime_revision: RegistryId | None = None`.
- Add `escalation: GenerationVerificationEscalation | None = None`.
- Define `GenerationVerificationEscalation`:
```python
class GenerationVerificationEscalation(VerificationModel):
    trigger: Literal["per_request", "failure_rate_window"]
    local_outcome: Literal["error", "unverifiable", "not_run"]
    local_error_code: RegistryId | None = None
    local_evidence_request_id: RegistryId | None = None
    claude_evidence_request_id: RegistryId
    local_provenance: GenerationVerificationProvenance | None = None
    claude_filled: Annotated[tuple[VerificationCheckRef, ...], Field(max_length=MAX_VERIFICATION_ITEMS)] = ()
    disagreements: Annotated[tuple[VerificationCheckRef, ...], Field(max_length=MAX_VERIFICATION_ITEMS)] = ()
```
- In `GenerationVerificationProvenance.is_trusted_verifier`:
```python
@property
def is_trusted_verifier(self) -> bool:
    local = None if self.escalation is None else self.escalation.local_provenance
    if local is not None and not local.is_trusted_verifier:
        return False
    return verification_trust(self.relation, self.independence_scope)
```

#### 3. Configuration Validation in `config.py`
Remove the hard refusal in `_validate_generation_pipeline_enabled`:
```python
# REMOVE:
if self.claude is not None and self.claude.escalation.allows("verification"):
    raise ValueError(GENERATION_VERIFICATION_ESCALATION_UNSUPPORTED)
```
Replace with coherent validation:
```python
if self.claude is not None and self.claude.escalation.allows("verification"):
    if not self.policy.allow_cloud:
        raise ValueError("Claude generation verification escalation requires policy.allow_cloud")
    if not self.claude.enabled:
        raise ValueError("Claude generation verification escalation requires claude.enabled")
    if self.verification.provider_id != "qwen":
        raise ValueError("Claude generation verification escalation requires local Qwen verifier")
    if self.claude.max_images < 1:
        raise ValueError("Claude generation verification requires room for candidate image")
```

#### 4. Orchestration in `accept_generation_candidates` (`generation_acceptance.py`)
In `accept_generation_candidates`:
For each candidate:
1. Dispatch local Qwen via `verifier.verify_generation_live(request)`.
2. Inspect result:
   - If local Qwen produced a report with `unverifiable_count > 0`, or failed with a retryable local code (`visual_verifier_timeout`, `visual_json_invalid`, `visual_verifier_unavailable`, `visual_verifier_output_invalid`), AND escalation is admitted:
   - Check ticket and reserve call in `ClaudeCallLedger` using `job_id` and role `"verification"`.
   - Dispatch Claude via `claude_verifier.verify_generation_live(claude_request)`.
   - Merge reports via `merge_verification_payloads`.
   - If disagreements exist, write durable records via `write_generation_disagreement_records`.
   - Construct `GenerationVerificationReport` with merged payload and `GenerationVerificationProvenance` containing `escalation` label.
3. Reference identity judgement (`judge_reference_identity`) remains 100% local and untouched.
4. Pass report to `judge_candidate`.

---

## 4. Open Questions for the User

1. **Candidate-Budget Allocation Strategy under the Shared 3-Call Job Cap**:
   - In generation, a job produces $n$ candidates (typically $n=4$). The job cap is strictly 3 Claude calls shared across planner, enhancer, and verifier (decision 245b).
   - If the planner escalated (1 call) and the enhancer escalated (1 call), exactly 1 Claude call remains.
   - If multiple candidates (e.g. Candidate 0 and Candidate 1) both have unverifiable checks:
     - **Option A (Greedy Order, Recommended)**: Candidates are processed sequentially ($c=0 \dots n-1$). Candidate 0 consumes the remaining call. Candidate 1 is refused escalation due to `ClaudeBudgetExhaustedError`, retains its local unverifiable verdict, and finishes `COMPLETED_UNVERIFIED`.
     - **Option B (Two-Pass Top-Candidate Prioritization)**: Perform local verification on all $n$ candidates first. Rank them based on satisfied checks and local DINO similarity. Only escalate the single top-ranked candidate that needs verification, preserving the remaining call for the best candidate.
   - *Question for User:* Do you approve Option A (simple, bounded, fail-closed) or Option B (two-pass ranking prior to escalation)?

2. **Durable Disagreement Schema Alignment**:
   - In correction, disagreement records use schema `claude-verification-disagreement-v1` and require `source_sha256`. Generation has no source image.
   - **Option A (Dedicated Schema, Recommended)**: Define `claude-generation-verification-disagreement-v1` which omits `source_sha256` and includes `candidate_index`, `ledger_sha256`, and `references_sha256`.
   - **Option B (Optional Field in Existing Schema)**: Update `claude-verification-disagreement-v1` to allow `"source_sha256": null` for generation jobs.
   - *Question for User:* Do you prefer a distinct schema version (Option A) to prevent confusion in PM audit tooling, or an optional nullable field in the v1 schema (Option B)?

3. **Clarification of Decision 245c for Generation**:
   - User requirement states: *"an automatic global-edit disagreement may end completed_unverified (245c)"*.
   - In correction, 245c applies specifically to global-edit structural comparison disagreements (`global_structure`).
   - Generation has no source image, no preservation goals, and no global structure comparisons. All checks in generation are prompt requirement checks.
   - Under standard rules (decision 242), a requirement check disagreement is merged as `VIOLATED`, forcing candidate verdict status to `NOT_COMPLETED` (hard failure).
   - *Question for User:* Confirm that in generation, a requirement check disagreement strictly ends `NOT_COMPLETED` and CANNOT end `COMPLETED_UNVERIFIED`, because 245c was exclusively scoped to global-edit structural preservation in correction.

4. **Reference Image Upload Policy to Cloud during Verification Escalation**:
   - When generating with retrieved references ($m \le 64$), local Qwen receives references as inline images.
   - When escalating verification to Claude:
     - Should reference images be transmitted to Anthropic API as inline images in the Claude verification request?
     - *Constraint check:* `AutomaticReferenceImage` objects currently cannot be transmitted to Claude without a verified cloud release authority (`ClaudeVisualVerifierTransport` lines 75–76 strictly raises `"Claude automatic-reference transport is unsupported"`).
   - *Question for User:* Confirm that if any reference image is an `AutomaticReferenceImage` without cloud release authority, cloud verification escalation is refused and the candidate remains in its local unverifiable state (`COMPLETED_UNVERIFIED`).

5. **Per-Profile Daily Quota Accounting**:
   - Decision 241 specifies: *"per-profile day share 10 counted before each call"*.
   - Currently, `claude_settings.py` sets `CLAUDE_ESCALATION_DAY_CEILING = 20`.
   - *Question for User:* Should generation share the single profile ledger `claude.ledger.path` and its `max_calls_per_day` budget with correction (competing for the same 10 daily calls), or should generation and correction have independent daily quotas configured per profile?

---

## 5. Verification & Compliance Statement

1. **Workspace Boundary**: All inspections and analysis were conducted strictly within `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\agy-work\genverifyesc-premortem-g`.
2. **Secrets Protection**: No files in `.secrets/` were accessed, inspected, or cited.
3. **Primary Source Integrity**: Every claim regarding types, contracts, functions, and errors cites exact files and line ranges in the repository codebase.
4. **Zero Background Processes**: No subagents, network sockets, background tasks, or daemon processes were spawned or left running.
5. **Modification Boundary**: Only `out/premortem.md` has been created or modified in accordance with instructions.
