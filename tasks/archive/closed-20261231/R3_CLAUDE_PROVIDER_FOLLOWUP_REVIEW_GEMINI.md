> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

PASS

# R3-CLAUDE-PROVIDER Follow-Up Review

- **Reviewer:** Independent Cross-Family Reviewer
- **Target Delta:** Codex Sol follow-up delta (`DELTA.diff`, `src/verification_contracts.py`, `src/correction_review_operator.py`, `tasks/R3_CLAUDE_PROVIDER_TASK.md`)
- **Reference Briefs:** `FIX_BRIEF.md`, `PRIOR_REVIEW_CLAUDE.md`
- **Scope & Mode:** Workspace-only static analysis; no commands executed; no credential access
- **Verdict:** PASS (0 findings)

---

## Per-Item Status Table

| Item ID | Severity | Status | File & Line Evidence | Description / Resolution |
|---|---|---|---|---|
| **R1** | test | **FIXED** | `tests/unit/test_candidate_coordinator.py:1761, 1902-1917, 2599-2630` in `DELTA.diff` | Removed stale `"visual_not_independent"` row from `test_automatic_composite_missing_or_mismatched_evidence_pauses` which incorrectly expected a pause under default `trust_all`. Added `test_automatic_composite_self_verification_obeys_scope` parameterizing all three scopes (`trust_all`, `model`, `provider`): asserts completion under `trust_all` with `reason_code="candidate_accepted_automatically"`, asserts pause (`AWAITING_CANDIDATE_REVIEW`) under `model` and `provider`, and verifies truthful recording of `relation="same_model"` and `independent_visual_evidence=False` across all scopes. |
| **N-a** | P3 | **FIXED** | `tests/unit/test_claude_followup.py:253-285` in `DELTA.diff` | Added tracked regression test `test_unknown_planner_refuses_before_claude_reservation` covering `"unknown-planner"`, `"configured_vision"`, `"openai_compatible"`, `"qwen-local"`, and `"qwen-primary"`. Injected sentinel on `ledger.reserve` verifies no reservation occurs; asserts `ValidationError` on request validation, 0 factory client constructions, and 0 held/consumed budget. Kills reviewer mutant m1. |
| **N-b** | P3 | **FIXED** | `src/image_correction/verification_contracts.py:233-249` (`_PROVIDER_LINEAGES`), `DELTA.diff:23-28, 121-133, 286-565, 598-619` | Removed fixture-only aliases `qwen-local` and `qwen-primary` from `_PROVIDER_LINEAGES`. Swept all 12 test fixture and consumer files to use canonical `qwen-requirement-planner`. Confirmed no production producer emits either retired ID in source code. Retired IDs now fail closed in request validation and fork admission. |
| **N-c** | P3 | **FIXED** | `src/image_correction/correction_review_operator.py:1229-1234`, `tests/unit/test_reviewed_fork.py:575-597` in `DELTA.diff` | Added immediate allowlist check via `provider_lineage_identity(packet.planner_provider_id)` at fork admission in `fork_reviewed_child`, raising `OperatorReviewError("fork planner provider identity is not allowlisted")`. Tracked test `test_reviewed_fork_unknown_provider_refuses_at_admission` uses a sentinel on `_load_parent_evidence` to prove unknown and retired IDs refuse before parent evidence loading, child creation, or editor execution. |

---

## Detailed Review and Analysis

### 1. Item R1: Coordinator Scope Alignment (Decision 196)

- **Requirement:** `test_automatic_composite_missing_or_mismatched_evidence_pauses[visual_not_independent]` previously expected a pause, but under committed Decision 196, `trust_all` (default) trusts same-model verification, making automatic completion the correct behavior. The pause should only be expected under `model` and `provider` scopes. Add a `trust_all` row expecting completion with `independent_visual_evidence=False` and the relation recorded.
- **Evidence & Findings:**
  - In `tests/unit/test_candidate_coordinator.py`, `"visual_not_independent"` was removed from `test_automatic_composite_missing_or_mismatched_evidence_pauses` (`DELTA.diff` lines 142, 150-160). This test runs under default settings (`CandidateReviewMode.AUTOMATIC` with default `independence_scope="trust_all"`). In that mode, same-model verification is trusted under Decision 196, so expecting a pause was a test defect.
  - Added new parameterized test `test_automatic_composite_self_verification_obeys_scope(project_tmp, scope)` across `["trust_all", "model", "provider"]`:
    - Under `scope == "trust_all"`, asserts `outcome.state is CorrectionJobState.COMPLETED` and `outcome.reason_code == "candidate_accepted_automatically"`.
    - Under `scope in ("model", "provider")`, asserts `outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW`.
    - In all scopes, re-derives provenance without stale relation (`values.pop("relation")`), applies `apply_result_gate`, and asserts:
      - `decision.independent_visual_evidence is False`
      - `provenance.relation == "same_model"`
      - Stored artifact summary matches:
        - `summary["visual_report"]["provenance"]["relation"] == "same_model"`
        - `summary["visual_report"]["provenance"]["independence_scope"] == scope`
        - `summary["final_decision"]["independent_visual_evidence"] is False`
- **Assessment:** Fully satisfies Decision 196 and the brief specification. Status: **FIXED**.

### 2. Item N-a: Mutant m1 Kill (Request Unknown Planner Refusal)

- **Requirement:** Kill reviewer mutant m1 (removal of `VisualVerificationRequest.planner_provider_id` allowlist validator) with a tracked test demonstrating an unknown planner provider ID in `VisualVerificationRequest` is refused before any reservation or paid call.
- **Evidence & Findings:**
  - Added `tests/unit/test_claude_followup.py::test_unknown_planner_refuses_before_claude_reservation`.
  - Tested across: `["unknown-planner", "configured_vision", "openai_compatible", "qwen-local", "qwen-primary"]`.
  - Injected sentinel on `ledger.reserve` (`pytest.fail("unknown planner reached Claude ledger reservation")`).
  - Verifies `ValidationError` with match `"provider identity is not allowlisted"` is raised during `VisualVerificationRequest.model_validate`.
  - Verifies post-conditions: `assert not factory.calls` and `assert ledger.counts()["consumed_or_held"] == 0`.
  - If mutant m1 is applied (request validator omitted), model validation succeeds and `verifier.verify_live` trips the `forbidden_reservation` sentinel, killing the mutant before reaching Claude transport.
- **Assessment:** Rigorous gate and sentinel assertion. Status: **FIXED**.

### 3. Item N-b: Protocol Allowlist Sanitization (`qwen-local` and `qwen-primary`)

- **Requirement:** Remove `qwen-local` and `qwen-primary` from `_PROVIDER_LINEAGES` in `verification_contracts.py` if only test fixtures use them; update fixtures to canonical IDs; ensure no production producer emits them.
- **Evidence & Findings:**
  - `_PROVIDER_LINEAGES` in `src/image_correction/verification_contracts.py` (lines 233-249) removed `"qwen-primary": "qwen"` and `"qwen-local": "qwen"`.
  - Source search confirmed no production producer in `src/` emits either ID. Production planning uses `QWEN_PLANNER_PROVIDER_ID` (`"qwen-requirement-planner"`).
  - All 12 test fixture modules and test cases migrated from `qwen-primary` and `qwen-local` to `qwen-requirement-planner`:
    - `tests/unit/reviewed_placement_fixtures.py:130`
    - `tests/unit/test_composite_pipeline.py:294`
    - `tests/unit/test_correction_gate.py:307, 316, 325, 334`
    - `tests/unit/test_missing_object_placement.py:347, 356`
    - `tests/unit/test_observation_audit.py:369, 378`
    - `tests/unit/test_planner_binding.py:391`
    - `tests/unit/test_planner_schema_diagnostics.py:404`
    - `tests/unit/test_r3_semantic_attestation.py:417`
    - `tests/unit/test_relation_envelope.py:430`
    - `tests/unit/test_requirement_ledger.py:443, 452, 461, 470, 479, 488, 497, 506`
    - `tests/unit/test_requirement_planner.py:519, 528, 538, 549, 560`
    - `tests/unit/test_support_assembly.py:606, 615`
  - Unrelated model IDs (e.g. `planner_model_id="qwen3.5-2b"`) remain intact and distinct from provider IDs.
  - Both retired provider IDs are explicitly tested to refuse in `test_claude_followup.py` and `test_reviewed_fork.py`.
- **Assessment:** Clean removal with full test suite migration and zero hidden production producers. Status: **FIXED**.

### 4. Item N-c: Fork Admission Planner Allowlist Check

- **Requirement:** Check reviewed-fork packet planner ID against allowlist at fork admission, before editor runs.
- **Evidence & Findings:**
  - In `src/image_correction/correction_review_operator.py` lines 1229-1234:
    ```python
    from image_correction.verification_contracts import provider_lineage_identity

    try:
        provider_lineage_identity(packet.planner_provider_id)
    except ValueError as error:
        raise OperatorReviewError("fork planner provider identity is not allowlisted") from error
    ```
  - Located immediately after type checking `packet: ReviewedForkPacketFile`, before parent evidence lookup (`_load_parent_evidence`), child job instantiation, authorization registration, or editor invocation.
  - Tested in `tests/unit/test_reviewed_fork.py::test_reviewed_fork_unknown_provider_refuses_at_admission` with sentinel monkeypatch on `_load_parent_evidence` raising `pytest.fail`.
  - Successfully asserts early refusal with message `"planner provider identity is not allowlisted"` and confirms `h.qwen_calls == ["audit"]` (no extraneous calls).
- **Assessment:** Fail-closed early admission check; no regressions introduced. Status: **FIXED**.

---

## Security, Assertion Integrity, and Decision 196 Checks

1. **No Assertion Weakening:**
   - Removal of `"visual_not_independent"` from `test_automatic_composite_missing_or_mismatched_evidence_pauses` was strictly necessary because that test only asserts pauses under default `trust_all`.
   - The new test `test_automatic_composite_self_verification_obeys_scope` replaces and exceeds the prior test's coverage by asserting pauses under both `model` and `provider` scopes, and confirming `independent_visual_evidence=False` and `relation="same_model"` across all 3 scopes.
   - All other test edits update fixtures to canonical IDs without altering assertion semantics.
2. **Early Refusal Boundaries:**
   - Both early refusals (request validation and fork admission) fail closed before initiating resource-consuming actions (ledger reservations, client factory calls, parent evidence loading, or editor execution).
3. **No Unclassified Literals or Hidden Defaults:**
   - Configuration audit in `tasks/R3_CLAUDE_PROVIDER_TASK.md` properly classifies all touched identities as `configurable`, `protocol-bound`, `safety-bound`, or `test-only`.

---

## Findings Summary

- **P0 Findings:** 0
- **P1 Findings:** 0
- **P2 Findings:** 0
- **P3 Findings:** 0
- **Total Findings:** 0
