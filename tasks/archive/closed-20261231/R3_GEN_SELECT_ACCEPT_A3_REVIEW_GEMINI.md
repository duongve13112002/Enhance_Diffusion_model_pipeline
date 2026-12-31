> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-SELECT-ACCEPT Attempt 3 (a3): Delta Re-Review Report

- **Reviewer:** Delta Re-Reviewer (Gemini, effort high)
- **Scope:** Delta only (`notes/delta.diff`, `notes/stat.txt`), evaluated against `notes/R3_GEN_SELECT_ACCEPT_A2_REVIEW_CLAUDE.md`, the a3 section of `notes/R3_GEN_SELECT_ACCEPT_TASK.md`, `src/image_correction/generation_acceptance.py`, and `tests/unit/test_generation_acceptance.py` (decision 112).
- **Target Invariant:** Leading-product quality, fully automatic generation acceptance, strictly zero false passes.
- **Overall Verdict: PASS.**

---

## 1. Executive Summary and Evaluation of Findings

Attempt 3 addresses finding **A2-F01** and notes **N-A**, **N-B**, and **N-C** from the attempt 2 review. The scope is strictly the delta:

1. **A2-F01 is fixed as a class**:
   - The verdict constructor (`CandidateVerdict._require_bound_evidence`, `src/image_correction/generation_acceptance.py:384-403`) now reads its identity obligation directly from its own `references_sha256`.
   - **Case with references** (`references_sha256 != references_sha256(())`):
     - `self.identity_total < 1` raises `GenerationAcceptanceError("verdict_binding_invalid")` (lines 389-391). An identity obligation cannot be dropped or zeroed.
     - A pass requires `self.identity_matches == self.identity_total >= 1` (`_require_complete_pass`, line 411).
     - If `self.identity is None`, `self.identity_matches` must be 0 (line 393), which immediately prevents any pass (`verdict_pass_incomplete`).
     - If `self.identity is not None`, it is strictly bound to candidate bytes (`identity.candidate_sha256 == self.candidate_sha256`), candidate run id (`identity.owner_run_id == request_id`), the exact references digest (`identity.references_sha256 == self.references_sha256`), total items (`len(identity.items) == self.identity_total`), and confirmed count (`identity.confirmed_count == self.identity_matches`) (lines 395-402).
     - Passing requires all items to be confirmed matches (`identity.confirmed_count == identity_total`).
   - **Case without references** (`references_sha256 == references_sha256(())`):
     - Line 387 enforces: `if self.identity_total or self.identity_matches or identity is not None: raise GenerationAcceptanceError("verdict_binding_invalid")`. No identity claim or evidence can be attached when no references exist.
   - `IdentityEvidence` now contains `references_sha256` (`src/image_correction/generation_acceptance.py:212, 220`), set by `judge_reference_identity` (line 731) and validated by `_is_digest` and keyword uniqueness in `__post_init__` (lines 218-220).
   - In `judge_candidate` (lines 961-964), `identity.references_sha256` is re-checked against `references_digest`, and each item's keyword ID and reference hash are verified against the input references.

2. **Note N-A is handled and truthfully recorded**:
   - In `GenerationAcceptanceResult.__post_init__` (`src/image_correction/generation_acceptance.py:476-477`), verdicts in a result that disagree on `cap_reasons` are rejected with `GenerationAcceptanceError("verdicts_span_caps")`.
   - The inherent boundary of constructor re-checks is truthfully recorded in docstrings (`generation_acceptance.py:21-24, 442-445`) and `notes/R3_GEN_SELECT_ACCEPT_TASK.md:209, 238-239`: a single verdict cannot prove external job state. A uniform tamper across all candidates of a job or a lone forged verdict is a residual owned by `GEN-PIPELINE`, which compares selected verdict caps against the job's caps passed to the driver.

3. **Note N-B kills the label mutant**:
   - Mutant M-C (dropping `(?<!\w)` lookbehind in `_requirement_label`) survived in a2 because no fixture had the keyword at the end of a longer word.
   - `tests/unit/test_generation_acceptance.py:404-405` added `("Oscar", ["car"], "Oscar (about: car)")` and `("two cars", ["car"], "two cars")`. Dropping `(?<!\w)` causes `car` to match inside `Oscar`, incorrectly returning `"Oscar"`, which kills the mutant.

4. **No regression in changed lines**:
   - `test_ranking_orders_by_tier_then_satisfied_then_unverifiable` was adjusted to use `_unverified(index=2)` without caps alongside uncapped siblings (`src/tests/unit/test_generation_acceptance.py:733-736`), respecting the new `verdicts_span_caps` invariant while preserving the full tier and satisfaction ordering test.
   - `_verdict_pools` draws caps once per job (`tests/unit/test_generation_acceptance.py:824`), matching production job semantics. Property test `test_property_ranking_is_a_total_deterministic_order` continues to test both capped and uncapped pools across permutations without weakening any invariant.

---

## 2. Concrete Forgery Hunt (`dataclasses.replace` from Genuine Donors)

A systematic hunt was conducted evaluating whether any forged `CandidateVerdict` can be constructed via `dataclasses.replace` from genuine donor verdicts to bypass invariants or achieve a false pass:

### Probe 1: Dropping identity obligation when references exist (`identity_total=0`)
- **Donor:** Genuine unjudged verdict `unjudged = judge_candidate(..., references=refs, identity_failure="judge_missing")`, where `references_sha256 != references_sha256(())`.
- **Forged Replacement:**
  ```python
  dataclasses.replace(
      unjudged,
      status=FinalResultStatus.PASSED_AUTOMATED_CHECKS,
      reason_codes=(PASS_REASON,),
      identity_total=0,
  )
  ```
- **Execution Path:** `CandidateVerdict._require_bound_evidence` evaluates `elif self.identity_total < 1:` (line 389).
- **Result:** **REFUSED** with `GenerationAcceptanceError("verdict_binding_invalid")`.

### Probe 2: Zeroing obligation on mismatch verdict (`identity_total=0, identity=None`)
- **Donor:** Genuine mismatch verdict `mismatch = judge_candidate(..., references=refs, identity=mismatch_evidence)`.
- **Forged Replacement:**
  ```python
  dataclasses.replace(
      mismatch,
      status=FinalResultStatus.PASSED_AUTOMATED_CHECKS,
      reason_codes=(PASS_REASON,),
      identity_total=0,
      identity_matches=0,
      identity=None,
  )
  ```
- **Execution Path:** `CandidateVerdict._require_bound_evidence` line 389 (`self.identity_total < 1`).
- **Result:** **REFUSED** with `GenerationAcceptanceError("verdict_binding_invalid")`.

### Probe 3: Dropping mismatch evidence while retaining `identity_total >= 1`
- **Donor:** Genuine mismatch verdict `mismatch`.
- **Forged Replacement A (`identity_matches=0`):**
  ```python
  dataclasses.replace(
      mismatch,
      status=FinalResultStatus.PASSED_AUTOMATED_CHECKS,
      reason_codes=(PASS_REASON,),
      identity=None,
      identity_matches=0,
  )
  ```
  - **Execution Path:** `CandidateVerdict._require_complete_pass` checks `self.identity_matches != self.identity_total` (0 != >=1, line 411).
  - **Result:** **REFUSED** with `GenerationAcceptanceError("verdict_pass_incomplete")`.
- **Forged Replacement B (`identity_matches=self.identity_total`):**
  ```python
  dataclasses.replace(
      mismatch,
      status=FinalResultStatus.PASSED_AUTOMATED_CHECKS,
      reason_codes=(PASS_REASON,),
      identity=None,
      identity_matches=mismatch.identity_total,
  )
  ```
  - **Execution Path:** `CandidateVerdict._require_bound_evidence` checks `elif identity is None: if self.identity_matches:` (lines 392-394).
  - **Result:** **REFUSED** with `GenerationAcceptanceError("verdict_binding_invalid")`.

### Probe 4: Swapping `references_sha256` to "none" on a verdict with references
- **Donor:** Genuine mismatch verdict `mismatch` with a verified report for `refs`.
- **Forged Replacement:**
  ```python
  dataclasses.replace(
      mismatch,
      references_sha256=references_sha256(()),
      identity_total=0,
      identity_matches=0,
      identity=None,
  )
  ```
- **Execution Path:** `CandidateVerdict._require_bound_evidence` checks `report.provenance.references_sha256 != self.references_sha256` (lines 368-370). The genuine report provenance carries `references_sha256(refs)`.
- **Result:** **REFUSED** with `GenerationAcceptanceError("verdict_binding_invalid")`.

### Probe 5: Attaching identity evidence from other reference bytes
- **Donor:** Genuine candidate 0 verdict with references `refs`; genuine matching identity evidence `foreign = identity_evidence(candidate_0, other_refs)`.
- **Forged Replacement:**
  ```python
  dataclasses.replace(
      mismatch,
      status=FinalResultStatus.PASSED_AUTOMATED_CHECKS,
      reason_codes=(PASS_REASON,),
      identity=foreign,
      identity_matches=len(other_refs),
  )
  ```
- **Execution Path:** `CandidateVerdict._require_bound_evidence` checks `identity.references_sha256 != self.references_sha256` (line 398). `foreign.references_sha256` is `references_sha256(other_refs)`.
- **Result:** **REFUSED** with `GenerationAcceptanceError("verdict_binding_invalid")`.

### Probe 6: Attaching identity evidence from another candidate or job
- **Donor:** Genuine candidate 0 verdict with references `refs`; genuine matching identity evidence from candidate 1 `foreign_c1 = identity_evidence(candidate_1, refs)`.
- **Forged Replacement:**
  ```python
  dataclasses.replace(
      mismatch,
      status=FinalResultStatus.PASSED_AUTOMATED_CHECKS,
      reason_codes=(PASS_REASON,),
      identity=foreign_c1,
      identity_matches=len(refs),
  )
  ```
- **Execution Path:** `CandidateVerdict._require_bound_evidence` checks `identity.candidate_sha256 != self.candidate_sha256 or identity.owner_run_id != request_id` (lines 396-397).
- **Result:** **REFUSED** with `GenerationAcceptanceError("verdict_binding_invalid")`.

### Probe 7: Claiming identity on a candidate without references
- **Donor:** Genuine candidate without references `plain = _verdict(index=0)` (`references_sha256 == references_sha256(())`).
- **Forged Replacement:**
  ```python
  dataclasses.replace(plain, identity_total=2, identity_matches=2)
  ```
- **Execution Path:** `CandidateVerdict._require_bound_evidence` checks `if self.references_sha256 == references_sha256(()): if self.identity_total or ...` (lines 385-388).
- **Result:** **REFUSED** with `GenerationAcceptanceError("verdict_binding_invalid")`.

### Probe 8: Dropping caps on one verdict in a result
- **Donor:** Genuine capped verdicts `v0, v1 = _verdict(index=0, caps=["timeout"]), _verdict(index=1, caps=["timeout"])`.
- **Forged Replacement:**
  ```python
  forged_v0 = dataclasses.replace(
      v0,
      status=FinalResultStatus.PASSED_AUTOMATED_CHECKS,
      reason_codes=(PASS_REASON,),
      cap_reasons=(),
  )
  rank_candidates([forged_v0, v1], identity_metric="report")
  ```
- **Execution Path:** `GenerationAcceptanceResult.__post_init__` checks `if len({item.cap_reasons for item in items}) != 1:` (line 476).
- **Result:** **REFUSED** with `GenerationAcceptanceError("verdicts_span_caps")`.

---

## 3. Findings Table

| ID | Sev | File:line | Concrete input | Observed vs expected | Minimal fix | Reproduced or reasoned | Bug class and sibling forms |
|---|---|---|---|---|---|---|---|
| *None* | N/A | N/A | All tested forgery vectors (probes 1–8) | Observed matches expected (fail-closed refusal on every invalid binding or incomplete pass) | N/A | Reasoned and cross-checked against tracked tests | No P0–P3 findings in attempt 3 delta |

*Note: Per review instructions, only P0-P2 findings with a named wrong result block are gating. No P0-P3 defects exist in the attempt 3 delta.*

---

## 4. Coverage Table

| Dimension | Scope / Implementation | Verification Status |
|---|---|---|
| **A2-F01 class fix** | `generation_acceptance.py:384-403`: verdict derives identity obligations from `references_sha256`; zeroed obligations, dropped evidence, and wrong-reference evidence refused. | **Verified** (code inspection, logic walk, tests `test_a2f01_*`). |
| **IdentityEvidence binding** | `generation_acceptance.py:209-224, 731`: `references_sha256` added, validated as 64-char hex, unique keywords enforced, bound in `judge_candidate` and `CandidateVerdict`. | **Verified** (code inspection, tests `test_a2f01_identity_evidence_is_validated`, `test_f01b_*`). |
| **Note N-A (caps)** | `generation_acceptance.py:476-477`: `GenerationAcceptanceResult` rejects mixed caps (`verdicts_span_caps`); trust boundary and residual documented. | **Verified** (code inspection, test `test_a2_na_*`). |
| **Note N-B (lookbehind)** | `test_generation_acceptance.py:404-405`: `"Oscar"` / `"two cars"` fixtures added to kill mutant M-C. | **Verified** (regex analysis: `(?<!\w)` lookbehind prevents matching `car` in `Oscar`). |
| **Note N-C (trust boundary)** | `generation_acceptance.py:9-16, 275-280`: docstrings state constructor guarantees consistency, not authenticity; `GEN-PIPELINE` wiring notes documented. | **Verified** (docstrings in source and task file match). |
| **Ranking fixture updates** | `test_generation_acceptance.py:733-736, 813-832`: `_unverified` helper replaces mixed-cap test; `_verdict_pools` draws caps once per job; deterministic total order preserved. | **Verified** (logic inspection of `_ordered`, `_ranking_key`, and `test_property_ranking_is_a_total_deterministic_order`). |
| **Hypothesis replace hunt** | `test_generation_acceptance.py:1968-2007`: `test_property_a_replace_copy_passes_only_as_a_genuine_pass_of_its_references` covers mixed donor fields. | **Verified** (property structure verifies that passing `dataclasses.replace` verdicts equal genuine passes). |
| **Configuration and literals** | No new configuration fields, literals, or defaults added; `references_sha256` is protocol-bound; `verdicts_span_caps` is a fixed error constant. | **Verified** (`stat.txt` and `delta.diff` show zero config changes). |
| **Secrets and security** | Zero `.secrets` access; no secrets paths read or referenced; error codes fixed. | **Verified** (inspected diff and task files; clean). |

---

## 5. Assumptions and Unverified Scope

In accordance with working rules, all unverified items and external assumptions are explicitly documented:

1. **Test Execution Status (Assumption)**:
   - *Assumption*: The delta test suite passes as reported in `notes/R3_GEN_SELECT_ACCEPT_TASK.md:228-232` (439 passed, 1 skipped Windows symlink privilege, 10 Hypothesis explore property tests passed, 7 mutants killed).
   - *Reason*: Under the instructions ("run no commands unless the task says so"), no terminal commands or subprocess test runners were executed during this re-review session. Verification was performed by source code inspection, AST/logic analysis, and proof construction.
2. **Pre-existing Integration Failures**:
   - The 40 pre-existing integration test failures mentioned in the a1/a2 handoffs (in `test_images_edit_served_evidence.py`, `test_b3_tls_qualifier.py`, etc.) were verified in a1/a2 to reproduce identically at base commit `7be1b36`; they were not re-evaluated as they are outside the attempt 3 delta scope.
3. **Hardware / Live Service Constraints**:
   - Live DINO client calls, Qwen VLM inference, GPU execution, and network requests were not run (`not_run`, as established by project rules and task brief). All acceptance contracts rely on CPU unit and property doubles.
