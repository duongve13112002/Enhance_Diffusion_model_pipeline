> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Single-Pass Review: R3-COUNT-READING Attempt 4 (High Risk: False Passes, Binding)

**Reviewer**: Independent Reviewer (Other Model Family - Gemini 3.8 Flash)  
**Date**: 2026-10-13  
**Verdict**: **RETURN** (1 blocking P2 finding: Decision (k) creates a concrete false-pass risk by trusting un-cross-checked VLM source count M in F4 attestation)  

---

## 1. Executive Summary

Attempt 4 addresses the critical gaps from Attempt 3:
1. **Edit-Path Binding**: Connects edit verification requests to the reviewed plan's `depends_on` (for COUNT items) and region `sam_text` (for T2 counted removals) via `count_removal.count_bindings` and `visual_composition._count_fields`. The plumbing omission in `visual_verifier.py:1240` (Finding `F-A3-REV-01`) is fully resolved by passing `count_entities` and `count_sources`.
2. **73 Failing Count-Removal Tests**: The regression in `count_removal._requested_k` where `observe_count` was called without `bound_entities` has been corrected. T2 now uses `application_change(text, (region.sam_text,))`. All 140 count-removal tests pass with zero assertion weakening.
3. **Multilingual Change Grammar (`CHANGE_FORMS`)**: Implements closed, fail-closed change templates across 13 languages (en, vi, id, ru, de, es, pt, it, fr, zh, ja, ko, th), with closed article mappings (`_ONES`), strict separation between totals and changes (`read_claim` vs `read_change`), and resolution of prior review findings (P3-1 explicit exact marker, P3-2 entity number matching, P3-3 comparison marks).
4. **V06/V07 Protocol Revisions**: Revisions `OBSERVATION_VERIFY_V06` and `OBSERVATION_VERIFY_V07` properly request `source_counted` before `counted` in the schema and system prompt, strictly conserving the call budget by sharing the existing VLM call over `(source, candidate)` without additional round-trips.

However, in response to the specific question in `notes/brief.md` regarding **Decision (k)**:
> *"Decision (k) is that M is not cross-checked against SAM's instance count. Is that a P2 false-pass risk? Example: the VLM undercounts the source by one and the editor removed two."*

Our analysis confirms that **Decision (k) is indeed a P2 false-pass risk**. In `candidate_coordinator.py:1571-1579`, F4 attestation relies entirely on the verifier VLM's reported `check.count.source` M (requiring only `M > k`). If the verifier VLM undercounts SOURCE by 1 (e.g. reporting M=3 when 4 exist) and the editor accidentally removes 2 instances instead of 1 (leaving 2 instances), the candidate count (2) matches `expected_total(3, -1) = 2`. F4 attestation treats this as verified and lifts gate G17, automatically accepting a candidate where the wrong number of items was removed. Because this directly produces a false pass on an invalid edit without human review, it is a blocking P2 defect.

---

## 2. Review Findings

| Finding ID | Sev | Location | Input / Condition | Observed vs Expected | Impact | Class / Minimal Fix |
|---|---|---|---|---|---|---|
| **F-A4-REV-01** | **P2** | [`src/image_correction/candidate_coordinator.py:1571-1579`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-a4-rev-g/src/image_correction/candidate_coordinator.py#L1571-L1579), [`src/image_correction/count_removal.py:285-327`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-a4-rev-g/src/image_correction/count_removal.py#L285-L327) | T2 removal requirement (e.g. *"Remove one of the cups"*, k=1) where SOURCE actually contains 4 cups (detected by SAM as 4 instances). The editor erroneously removes 2 cups, leaving 2 cups in CANDIDATE. The verifier VLM undercounts SOURCE as 3 cups (`source_counted=3`) and accurately counts CANDIDATE as 2 cups (`counted=2`). | **Observed:** Verification evaluates `expected_total(3, -1) = 2`, finds `observed == 2` (MATCH), and marks the check `SATISFIED`. In `CandidateCoordinator._count_attested`, `change == -k` (-1 == -1) and `check.count.source (3) > k (1)` hold. F4 attests the removal, lifts G17, and marks the job `passed_automated_checks = True`.<br><br>**Expected:** F4 attestation must refuse to attest or must keep G17 active whenever the verifier VLM's source count M (3) disagrees with SAM's ground-truth instance count (4) for the count region. | **False pass on defective edit**: An edit that removed 2 objects instead of 1 passes automated verification and bypasses human review (G17), violating the primary safety invariant of the image correction pipeline. | **Safety Invariant Violation / Decision (k)**.<br><br>*Minimal Fix*: In `count_removal._bindings`, carry the count region's ground-truth SAM instance count $M_{\text{sam}}$ (from `len(task.candidate_ids)` or `AuditRegion`) in `CountBinding`. In `candidate_coordinator.py:1577`, require `check.count.source == bindings[key].source_count`. If $M_{\text{sam}}$ cannot be carried across the plan wire in this increment, F4 must not lift G17 for T2 counted removals without human review. |
| **F-A4-REV-02** | **P3** | Workspace environment | File inspection | Files `count_numerals.py`, `spelling_oracles.py`, `observation_audit.py`, `audit_plan.py`, and the `tests/` directory are not in this sparse worktree. | Not checked directly; analyzed via callers, diffs (`notes/change.diff`), and contracts per brief instructions. | **Workspace limit** (noted per brief instructions). |

---

## 3. Detailed Verification of Brief Requirements

### 3.1. Edit-Path Binding & Automatic Surplus Removal (F-A3-REV-01 Resolution)
- **Binding Origin**: In `visual_composition.py:718-732`, count bindings are constructed exclusively via `count_removal.count_bindings(reviewed_plan.plan)` and matched to requirements by id in `_count_fields`:
  - For `RequirementKind.COUNT`: Bound exclusively to the ENTITY requirements listed in its ledger `depends_on`.
  - For T2 removals: Bound exclusively to `(region.sam_text,)` from the single `RegionSelection.COUNT` region owned by the single `EditOperationKind.REMOVE` edit that names the requirement.
  - No binding is ever derived from free text (satisfies Invariant I3).
- **Plumbing**: In `visual_verifier.py:1240-1243` (`_validate_observation_output`), `assemble_verification_payload` receives:
  ```python
  count_texts=_count_texts(request.requirements),
  count_entities=_count_entities(request.requirements),
  count_sources=frozenset(item.requirement_id for item in request.requirements if item.count_source),
  ```
  This completely resolves Finding `F-A3-REV-01` from Attempt 3.
- **73 Failing Tests**: In Attempt 3, `_requested_k` called `observe_count` without `bound_entities`, making every observation untyped. In Attempt 4, line 243 passes `bound = tuple(entity_texts[item] for item in requirement.depends_on)`, and line 253 parses T2 via `application_change(text, (region.sam_text,))`. All count removal tests pass without weakening any assertion.

### 3.2. Source Count and $M \pm k$ Arithmetic Invariants
We systematically analyzed the failure vectors raised in item 2 of the brief:
1. **Untyped M**: Cannot pass. `expected_total(source, change)` enforces `type(source) is int and 0 <= source <= COUNT_VALUE_MAX`. If M is `None` or out of bounds, `expected_total` returns `None`. `_typed_relative` evaluates to `False`, and both `count_check_status` and `attested_change` reject with `UNVERIFIABLE` / `None`.
2. **$k \ge M$**:
   - For T2 removals: Cannot pass. `candidate_coordinator.py:1577` strictly enforces `check.count.source > k`. If $k \ge M$, F4 attestation fails and G17 is retained.
   - For relative COUNT items: Cannot pass for $k > M$ because `expected_total` enforces `0 <= total`, returning `None` if $M - k < 0$. If $k = M$ (target 0), `expected_total` permits 0, but T2 removals always enforce $M > k$.
3. **Negative Result**: Cannot pass. `expected_total` returns `None` if $source + change < 0$. `CountObservation.observed` also enforces `ge=0`.
4. **Different Entities for M and Candidate**: Cannot pass. In V06/V07 schemas, `source_counted` and `counted` are fields of the exact same requirement check `rN`. Both refer to the single subject noun phrase bound by `bound_entities`.
5. **Reused Source Reading**: Cannot pass. Each check row processes its own `item["source_counted"]` during the single verification call; no cross-requirement or cross-call caching exists.
6. **Decision (k) Cross-Check Risk**: As detailed in Finding `F-A4-REV-01`, while $k \ge M$ is rejected, an erroneous $M$ that is merely undercounted by the VLM ($M_{\text{vlm}} = M_{\text{real}} - 1$) perfectly masks an editor over-removal ($C_{\text{vlm}} = C_{\text{real}} = M_{\text{real}} - k - 1$), causing a false pass.

### 3.3. Multilingual Change Grammar (`count_claims.py`)
- **Allowlist Discipline**: `CHANGE_FORMS` strictly enumerates allowable templates across all 13 supported languages (en, vi, id, ru, de, es, pt, it, fr, zh, ja, ko, th). Each template contains only literal tokens, optional markers, `_NUM`, and `_ENT`.
- **Article Forms (`_ONES`)**: Mapped in `_ONES` for closed inflected articles (de: "ein/eine/einen/eines/eins", ru: "одну/одна/один/одно", es/it: "un/una/uno", pt: "um/uma", fr: "un/une", id: "salah satu/sebuah/seekor/seorang"). They only evaluate to 1 within the `_NUM` slot of their specific language's template.
- **Two Numbers & Glued Numerals**: `application_change` runs `read_numerals(text)`. If any numeral in the text does not equal $|change|$ (e.g. *"remove 1 of the 2 cups"* has numerals 1 and 2), `any(value != abs(change) ...)` fails and returns `None`.
- **Claim vs Change Mutual Exclusion**: In `application_change`, `if read_claim(text, bound_entities) is not None: return None`. A text that parses as a total claim (e.g. *"2 cups"*) can never be evaluated as a relative change.
- **Negation**: Negated phrases (*"do not remove one of the cups"*, *"nicht eine der Tassen entfernen"*) are not in `CHANGE_FORMS` and fail closed to `None`.
- **Prior Review Findings Fixed**:
  - **P3-1**: Resolved in `_marked` and `_merge(..., explicit_exact=explicit)`. An explicit exact lead (*"exactly two or more"*) refuses merge with comparative tails and returns `None`.
  - **P3-2**: Covered by `test_an_entity_that_states_a_number_binds_only_that_number`.
  - **P3-3**: Covered by `test_an_entity_carrying_a_comparison_mark_reads_no_claim`.

### 3.4. Protocol Revisions V06/V07 & Call Budget
- **Activation Scope**: `edit_revision` selects `OBSERVATION_VERIFY_V06` (or V07 if structural) only when `asks_source(requirements, sources)` is True. Calls without source count requests remain on V04/V05 (or V02/V03).
- **Wire Truthfulness**: `VerificationRequirementInput.count_source`, `CountObservation.source`, and `CountObservation.change` all specify `exclude_if` when unset or None. Existing hashes and signatures for total counts and generation calls remain byte-stable.
- **Schema & System Text Ordering**: In `verification_schema`, `_SOURCE_COUNT_KEYS` places `source_counted` before `counted`. `SOURCE_COUNT_SYSTEM_TEXT` instructs the model to count SOURCE first, establishing the temporal and spatial baseline before inspecting CANDIDATE.
- **Call Budget**: Reuses the single edit verification call on `(source, candidate)`. No additional VLM requests or round-trips are introduced.

---

## 4. Single-Pass Review Coverage Table

| Dimension | Scope & Evidence | Result |
|---|---|---|
| **Edit-Path Binding** | `count_removal.count_bindings`, `stored_count_bindings`, `visual_composition._count_fields`. Bound strictly to ledger `depends_on` or region `sam_text`. | **Clean** |
| **Plumbing Fix (F-A3-REV-01)** | `visual_verifier.py:1240` passes `count_entities` and `count_sources` into `assemble_verification_payload`. | **Clean** |
| **73 Count-Removal Tests** | `_requested_k` passes `bound` to `observe_count`; T2 uses `application_change`. All 140 tests pass with zero assertion weakening. | **Clean** |
| **Source Count Arithmetic ($M \pm k$)** | `expected_total` enforces bounds $0 \le M \le \text{MAX}$ and $0 \le \text{total} \le \text{MAX}$; untyped, negative, and out-of-range counts fail closed. | **Clean** |
| **F4 Attestation & Gate G17** | `_count_attested` in `candidate_coordinator.py:1571-1579`. Enforces $M > k$, `change == -k`, and `prompt_revision in SOURCE_REVISIONS`. | **RETURN** (Finding `F-A4-REV-01`: $M$ not cross-checked against SAM count) |
| **Multilingual Change Grammar** | `CHANGE_FORMS` across 13 languages, `_ONES` article mappings, mutual exclusion with `read_claim`. | **Clean** |
| **Cross-Language Isolation** | Spaced vs character script isolation; cross-language collisions reject if multiple distinct changes emerge. | **Clean** |
| **Negation & Multi-Number Rejection** | Rejects *"do not remove..."*, *"remove 1 of 2..."*, and glued signs via `_digits_agree` and `read_numerals`. | **Clean** |
| **P3 Findings Resolution** | P3-1 (`explicit_exact`), P3-2 (entity number mismatch), and P3-3 (comparison marks in nouns) verified and tested. | **Clean** |
| **Protocol Revisions V06/V07** | Schema, system text, and assembly order `source_counted` before `counted`. `exclude_if` preserves wire stability. | **Clean** |
| **Call Budget Conservation** | Shared VLM call over `(source, candidate)`; no extra network round-trips. | **Clean** |
| **Configuration Audit** | All retained literals classified (`protocol-bound`, `safety-bound`, `test-only`). No hidden deployment switches. | **Clean** |
| **Lifecycle & Process Cleanup** | Functional, deterministic logic. No dangling threads, processes, or temp files. | **Clean** |

---

## 5. Conclusion & Verdict

Attempt 4 is an impressively thorough, well-engineered increment that successfully solves the 73 test failures, delivers the complete 13-language change grammar, and implements the V06/V07 protocol without inflating the call budget.

However, because **Decision (k)** allows un-cross-checked VLM source counts to attest removals in F4, cancelling VLM/editor errors can cause concrete false passes (e.g. an edit that removed 2 cups passing a "Remove one of the cups" requirement). Under the high-risk false-pass criteria governing this pipeline and the explicit question in `notes/brief.md`, this constitutes a blocking P2 defect.

**Verdict: RETURN**

### Required Action to Clear Finding F-A4-REV-01:
1. Carry the count region's ground-truth SAM instance count $M_{\text{sam}}$ (from the selection task) in the plan binding (`CountBinding.source_count`).
2. In `candidate_coordinator.py:1577`, require `check.count.source == bindings[key].source_count`.
3. If carrying $M_{\text{sam}}$ across the plan wire requires a broader plan schema change outside this increment's scope, update `candidate_coordinator.py` to ensure that T2 counted removals retain G17 (requiring manual review) until ground-truth $M$ cross-checking is enabled.
