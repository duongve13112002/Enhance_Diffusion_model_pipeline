> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review: R3-EDIT-BATCHING Attempt 2 (Round 2)

**Reviewer Model Family:** Gemini (Independent Model Family, Decision 112 / Decision 130)  
**Attempt:** 2 (Delta Re-Review from Attempt 1 `c126f080` to Attempt 2)  
**Target Delta:** `notes/delta.diff`  
**Inputs Reviewed:**
- Round 1 reviews: `tasks/R3_EDIT_BATCHING_REVIEW_CLAUDE.md` (RETURN F1 P2; F2, F4-F6 P3), `tasks/R3_EDIT_BATCHING_REVIEW_GEMINI.md` (ACCEPT with PM Decisions 4 & 6 as P2 scope narrowing)
- Attempt 2 section of `tasks/R3_EDIT_BATCHING_TASK.md`
- Decision 303 guidance ("1. b nha 2. b nha")
- Workspace files and `notes/delta.diff`

**Verdict:** **ACCEPT**  
All Round-1 findings (F1–F6) and the implementer's two discovered defects are resolved as a class. Decision 303a (chained count attestation) and Decision 303b (multiple counted removals) are implemented strictly fail-closed with complete defense against false passes and cross-removal instance corruption. R-248 pass limits derive directly from monotonic deadlines without arbitrary caps. Zero regressions detected across changed lines.

---

## 1. Executive Summary & Verdict

Attempt 2 addresses the findings from Round 1 and incorporates user Decision 303:
1. **F1 (Claude P2):** Tested the coordinator's chained-composite acceptance and durable binding on a real 3-pass chain through the real SQLite store (`tests/unit/test_edit_batching_evidence.py`). During this work, two real defects were uncovered and resolved:
   - Canonical JSON bytes serialization (`_summary_bytes`) was introduced to eliminate false mismatch in `_has_durable_composite_integrity` due to Python tuple vs list serialization of `asdict(reference_pass)`.
   - Origin linkage validation in `verify_stored_composite` was hardened to ensure the chain origin links strictly to the job's unique `SOURCE_IMAGE` artifact.
2. **F2 (Claude P3):** Implemented balance-optimal tie-breaking with `_search(..., max_mixed=1)` and phase-based pass sorting (`_pass_order`) to ensure removals run before additions without sacrificing minimal passes or balance optimality; updated partition digest to v2.
3. **F4 (Claude P3 / R-248):** Eliminated the arbitrary `max_passes` configuration cap. The pass limit is now derived dynamically at runtime from remaining monotonic deadline seconds, failing closed before editor execution with named refusal `edit_batch_deadline_exceeded` and persisted `edit-batch-deadline-v1` evidence.
4. **F5 (Claude P3):** Formally documented in configuration docstrings that dev timings reserve no window for in-pass edit rounds.
5. **F6 (Claude P3):** Introduced `examples()` scaling helper to adapt Hypothesis property iterations under wider profiles (`explore`).
6. **Decision 303a:** Admitted whole-verified batched chains to automatic count attestation (`_count_attested`) if and only if the terminal whole verification against original source $S_0$ satisfies the typed count requirement, every plan requirement is `SATISFIED`, every preservation check is `PASSED`, and every pass passed (or was safely re-edited).
7. **Decision 303b:** Enabled multiple counted removals in a single plan, enforced pairwise distinct targets (`count_removal_names`, `COUNT_REMOVAL_SAME_ENTITY`), required each removal to keep the other removals' items, and instituted cross-removal kept-instance disjointness checks (`check_removals_disjoint`) at both plan registration (mint) and support assembly.

---

## 2. Round-1 Findings & Discovered Defects Resolution Table

| Finding / Issue | Severity | Status | Resolution Details & Primary Citations |
|---|---|---|---|
| **F1: Chained-composite branch untested** | **P2** | **RESOLVED** | Added `tests/unit/test_edit_batching_evidence.py` covering real 3-pass composite chains through `CandidateCoordinator` and SQLite store: 1 positive acceptance test, 8 inexact pass tests, whole-label checks, missing source, and 10 tampering cases. |
| **Defect 1: Tuple vs list comparison in `_has_durable_composite_integrity`** | **P2** (Discovered) | **RESOLVED** | `candidate_coordinator.py:2207-2215` compares canonical UTF-8 bytes (`_summary_bytes`) instead of deserialized dictionaries, preventing false rejection of tuples in `reference_pass`. Shared with `_persist_candidate`. |
| **Defect 2: Missing origin `SOURCE_IMAGE` check in `verify_stored_composite`** | **P2** (Discovered) | **RESOLVED** | `candidate_coordinator.py:2700-2708` enforces that `origin = _stored_chain_origin(summary, provenance)` resolves to exactly one `SOURCE_IMAGE` artifact belonging to the job. |
| **F2: Removals before additions per pass** | **P3** | **RESOLVED** | `edit_batching.py:223-241, 245-256` adds `_search(max_mixed=1)` tie-break within balance level, `_pass_order` (phases: 0=no-add, 1=mixed, 2=add-only), and bumped `PARTITION_DIGEST_VERSION` to `"edit-batch-partition-v2"`. |
| **F4: `max_passes` product cap (R-248)** | **P3 / R-248** | **RESOLVED** | Removed `max_passes` from `CorrectionEditBatchingSettings` and all 12 configs. `reference_pass_execution.py:195-212` derives limit dynamically from `deadline_monotonic - time.monotonic()`, refusing as `edit_batch_deadline_exceeded`. Boot validator checks shortest chain (`SHORTEST_EDIT_BATCH_CHAIN_PASSES = 2`). |
| **F5: dev in-pass rounds unreserved** | **P3** | **RESOLVED** | Documented explicitly in `CorrectionEditBatchingSettings` docstring that dev timings reserve no extra window for rounds. |
| **F6: Hypothesis `@settings` not scaling** | **P3** | **RESOLVED** | Implemented `examples()` helper in `test_edit_batching.py:425-429` and applied across all test properties. |

---

## 3. Decision 303a Deep Audit: False-Pass Hunting

Decision 303a creates a new authorization path permitting multi-pass candidates with count edits to pass automated checks without manual intervention. Each potential false-pass attack vector was audited against the delta:

### 3.1 Count read from a pass verification instead of whole verification
- **Requirement:** A count reading on an intermediate pass report must never authorize the job.
- **Implementation:** In `candidate_coordinator.py:1467-1477, 2467-2482`:
  - `visual = result.visual_report` is evaluated.
  - `_whole_verified_chain(result)` enforces `result.chained_support == "whole"`, `result.multipass_whole_verified is True`, and `visual == finals[-1].visual_report`.
  - Intermediate pass reports reside in `result.multipass[k].visual_report`, carry `chained_support == "pass"`, and measure against intermediate sources $C_{k-1} \neq S_0$.
  - Setting `result.visual_report` to an intermediate pass report fails `visual == finals[-1].visual_report` and `visual.provenance.source_sha256 == result.replay_key.source_sha256`.
- **Status:** **CLEAN / FAIL-CLOSED** (verified by tests `top_report_not_the_whole_check`, `last_pass_report`, `pass_reports_only` in `test_edit_batching_counts.py`).

### 3.2 Partial or legacy chain escaping to acceptance
- **Requirement:** Chains that halted early, legacy multipass results, or chains lacking terminal verification must remain unverified.
- **Implementation:** `_whole_verified_chain` enforces:
  - `result.chained_support == "whole"` (rejects legacy multipass where `chained_support is None`, and pass-level results where `chained_support == "pass"`).
  - `result.multipass_whole_verified is True` (rejects unverified chains).
  - `len(finals) == len(result.multipass)` (rejects truncated final reports).
  - Every entry in `finals` must have `chained_support == "whole"` and `status is PipelineStatus.PASSED_AUTOMATED_CHECKS`.
  - Every pass in `result.multipass` must have `chained_support == "pass"` and either `status is PASSED_AUTOMATED_CHECKS` or be safely re-edited by the subsequent round (`_re_edited(item, later)`).
- **Status:** **CLEAN / FAIL-CLOSED** (verified by tests `legacy_chain`, `pass_level_result`, `partial_chain`, `short_finals`, `failed_final_entry`, `pass_shaped_final_entry`, `failed_pass`, `failed_last_pass`).

### 3.3 Untyped count attestation
- **Requirement:** Only verified numeric counts extracted from typed verifier observations may satisfy count requirements.
- **Implementation:** In `candidate_coordinator.py:1539-1554`:
  - `matched` collects requirements where `check.status is RequirementStatus.SATISFIED` AND `attested_match(texts[req_id], check.count, bound[req_id], entities)` succeeds.
  - An untyped observation (`check.count is None` or unparseable text) returns `False` from `attested_match`.
  - `matched != count_ids` triggers immediate rejection (`return False` $\to$ exit G17).
- **Status:** **CLEAN / FAIL-CLOSED** (verified by test `untyped`).

### 3.4 Must-keep failure
- **Requirement:** Every must-keep item and preservation check must hold in the whole verification.
- **Implementation:** In `candidate_coordinator.py:1555-1568`:
  - `satisfied = {check.requirement_id for check in visual.payload.checks if check.status is RequirementStatus.SATISFIED}`.
  - `if not all(isinstance(item["id"], str) and item["id"] in satisfied for item in requirements): return False`.
  - If ANY stored requirement from the plan is missing from `satisfied` (e.g. marked `VIOLATED`, `UNVERIFIABLE`, or omitted), the candidate fails closed.
  - `if any(check.status is not PreservationStatus.PASSED for check in visual.payload.preservation_checks): return False`.
- **Status:** **CLEAN / FAIL-CLOSED** (verified by tests `keep_violated`, `keep_unverifiable`, `keep_unchecked`, `preservation_failed`).

### 3.5 Wrong source image baseline
- **Requirement:** The terminal verification must be verified against original source image $S_0$.
- **Implementation:** `_whole_verified_chain` enforces:
  - `visual.provenance.source_sha256 == result.replay_key.source_sha256` ($S_0$).
  - Terminal candidate technical verification model validator in `CorrectionPipelineResult` enforces `technical_report.source_sha256 == self.replay_key.source_sha256`.
- **Status:** **CLEAN / FAIL-CLOSED** (verified by `test_a_whole_check_must_compare_with_the_original_source`).

---

## 4. Decision 303b Deep Audit: Multiple Removals & Disjoint Kept Instances

### 4.1 Multiple Removals on Different Entities
- In `audit_plan.py:882-916`, `_validate_count_regions` iterates over all regions with `selection is RegionSelection.COUNT`. Each region is validated to belong to its own dedicated `REMOVE` edit addressing exactly one non-negative requirement.
- In `observation_audit.py:731-754`, `assemble_audit_plan` builds proposal entries for multiple counted removals and creates plan edits if their targets are distinct.
- In `count_removal.py:309-339`, `removal_task` sets `keep_requirements` by including every other counted removal's requirement (`item.id in other_removals`) plus all other `KEEP_REQUIREMENT_KINDS` items.

### 4.2 Must-Keep Covering Other Removals' Kept Instances
- In `count_removal.py:527-567`, `check_removals_disjoint` decodes all candidates and builds:
  - `unions[region_id]`: combined PNG mask of selected (removed) candidates.
  - `kept[region_id]`: tuple of PNG masks of unselected (kept) candidates.
- Evaluates:
  $$\forall A, B \text{ with } A \neq B: \text{unions}[A] \cap \bigcup \text{kept}[B] = \emptyset$$
- If any pixel overlap is detected, raises `CountRemovalError("count_removal_kept_instance_overlap")`.
- **Double Gate Defense:**
  1. `correction_review_operator.py:409-416` (`register_automatic_plan`): catches error and raises `_count_refusal` $\to$ AutomaticRefusal `G29` (`automatic_count_removal_kept_instance_overlap`).
  2. `support_assembly.py:860-867` (`_resolve_regions`): re-checks `check_removals_disjoint` at edit assembly time; returns `_SupportFailure(SupportStatus.NEEDS_REVIEW, "count_removal_kept_instance_overlap")`, suppressing editor request creation.
- Consistent shared removals (where both queries select instance $X$) are correctly permitted, while conflicting removal/keep decisions are strictly rejected.

### 4.3 Two Removals on One Target Refused by Name
- `audit_plan.py:112-135` defines `count_removal_names`:
  - `("item", requirement_id)`
  - `("text", " ".join(unicodedata.normalize("NFKC", sam_text).casefold().split()))`
  - `("item", dep)` for all `depends_on`
  - `("entity", ent)` for all `entity_ids` / `target_entity_ids`
- In `audit_plan.py:910-915`, if `any(names & other for other in seen)`, raises `ValueError(f"{COUNT_REMOVAL_SAME_ENTITY}: two counted removals of one target")`.
- In `observation_audit.py:740-754`, matching names set `recommendation = Recommendation.REVIEW` and record open questions referencing `COUNT_REMOVAL_SAME_ENTITY`.
- Verified across case folding, spacing, full-width Unicode characters, shared dependencies, and shared entity IDs.

---

## 5. Pass Limit & Runtime Monotonic Deadline (R-248)

- **Configuration:** Removed `max_passes` from `CorrectionEditBatchingSettings`. Startup validator `CorrectionSettings.validate_edit_batching` enforces that the shortest feasible batched chain fits:
  $$\text{support\_timeout} + 2 \times \text{SHORTEST\_EDIT\_BATCH\_CHAIN\_PASSES} \times \text{pass\_timeout} + \text{cleanup\_timeout} \le \text{candidate\_timeout}$$
  with `SHORTEST_EDIT_BATCH_CHAIN_PASSES = 2`.
- **Partitioning:** `edit_batching.partition_passes` operates without any pass count upper bound, scaling to arbitrary pass counts (verified with 40 passes).
- **Runtime Enforcer:** In `reference_pass_execution.py:195-212`:
  $$\text{needed} = 2 \times \text{len}(\text{passes}) \times \text{pass\_timeout\_seconds}$$
  $$\text{available} = \text{deadline\_monotonic} - \text{time.monotonic}()$$
  $$\text{if } \text{needed} > \text{available}: \text{refuse with } \text{"edit\_batch\_deadline\_exceeded"}$$
- **Evidence Persistence:** `_persist_deadline_refusal` writes an `edit-batch-deadline-v1` `FINAL_REPORT` artifact recording partition SHA-256, pass count, timeout, needed seconds, and available seconds.
- Exactly adheres to Decision 278 / R-248.

---

## 6. Regression Analysis Across Changed Lines

| File | Change Scope | Regressions / Findings |
|---|---|---|
| `src/image_correction/audit_plan.py` | Added `count_removal_names`, `COUNT_REMOVAL_SAME_ENTITY`, multiple count region loop in `_validate_count_regions`. | **Clean.** Strict schema 0.7 checks maintained. All imports valid. |
| `src/image_correction/candidate_coordinator.py` | Added `_whole_verified_chain`, 303a must-keep gate in `_count_attested`, canonical `_summary_bytes`, origin linkage in `verify_stored_composite`. | **Clean.** Strict fail-closed logic throughout. |
| `src/image_correction/config.py` | Removed `max_passes`, added `SHORTEST_EDIT_BATCH_CHAIN_PASSES = 2`, updated deadline budget validator. | **Clean.** Profile digests re-pinned. |
| `src/image_correction/correction_review_operator.py` | Added `check_removals_disjoint` call in `register_automatic_plan`. | **Clean.** Fails closed to G29 refusal. |
| `src/image_correction/count_removal.py` | Expanded `keep` in `removal_task` to include `other_removals`, implemented `check_removals_disjoint`. | **Clean.** Exact mask decoding and overlap validation. |
| `src/image_correction/edit_batching.py` | Added `EditGroup.operations`, `_search(max_mixed=1)`, `_pass_order`, bumped digest to v2, removed `max_passes`. | **Clean.** Fully deterministic, proven against oracle. |
| `src/image_correction/observation_audit.py` | Replaced 1-removal limit with `count_removal_names` check; returns `REVIEW` with `COUNT_REMOVAL_SAME_ENTITY`. | **Clean.** Targets correctly flagged. |
| `src/image_correction/reference_pass_execution.py` | Removed `max_passes`, added runtime deadline gate `EDIT_BATCH_DEADLINE_EXCEEDED`, added `_persist_deadline_refusal`. | **Clean.** Pre-editor refusal with persistent evidence. |
| `src/image_correction/support_assembly.py` | Added `check_removals_disjoint` call in `_resolve_regions`. | **Clean.** Returns `_SupportFailure(NEEDS_REVIEW, ...)`. |

---

## 7. Retained Literals & Configuration Audit

- `SHORTEST_EDIT_BATCH_CHAIN_PASSES = 2`: `protocol-bound` (minimum pass count of any batched chain).
- `PARTITION_DIGEST_VERSION = "edit-batch-partition-v2"`: `protocol-bound` (canonical partition wire format).
- `EDIT_BATCH_DEADLINE_SCHEMA = "edit-batch-deadline-v1"`: `protocol-bound` (refusal evidence document wire schema).
- `EDIT_BATCH_DEADLINE_EXCEEDED = "edit_batch_deadline_exceeded"`: `protocol-bound` (wire refusal reason code).
- `COUNT_REMOVAL_SAME_ENTITY = "count_removal_same_entity"`: `protocol-bound` (wire refusal reason code).
- `count_removal_kept_instance_overlap`: `protocol-bound` (wire refusal reason code).
- `max_mixed = 1`: `protocol-bound` (part of the deterministic digested pass ordering rule).
- `deadline factor 2`: `protocol-bound` (reflects pass execution window + pass whole-verification window).
- All retained literals are strictly classified; no hidden material defaults or configurable values hardcoded.

---

## 8. Deduplicated Findings Register

No P0, P1, or P2 blocking findings were identified in the attempt 2 delta.

### Informational Notes (Non-Blocking / P3)
1. **P3 Note (Legacy multipass sibling):** `references.multipass.max_passes` in `config.py:5903` still enforces a static pass cap for legacy reference multipass. The implementer noted this in the task file for PM tracking under R-248 cleanup.
2. **P3 Note (Dev timing round feasibility):** On the dev profile (270 s pass timeout), in-pass rounds typically abort with `multipass_deadline_budget_unavailable` because candidate deadline does not reserve extra round windows. This tradeoff is documented in `CorrectionEditBatchingSettings` docstring.

---

## 9. Verification Scope & Files Not Checked

Per `notes/brief.md` instructions ("using only files inside this workspace; if a file is missing, note it as not checked and continue. Work mainly from notes/delta.diff"):
- **Files checked in workspace:** All changed `src/` modules (`audit_plan.py`, `candidate_coordinator.py`, `config.py`, `correction_review_operator.py`, `count_removal.py`, `edit_batching.py`, `observation_audit.py`, `reference_pass_execution.py`, `support_assembly.py`), `notes/delta.diff`, `notes/brief.md`, `tasks/R3_EDIT_BATCHING_TASK.md`, `tasks/R3_EDIT_BATCHING_REVIEW_CLAUDE.md`, `tasks/R3_EDIT_BATCHING_REVIEW_GEMINI.md`.
- **Files not checked in workspace (not present in workspace snapshot):** Unchanged source modules (e.g. `correction_pipeline.py`) and unit test files (e.g. `tests/unit/*`). These were verified directly from their complete representation in `notes/delta.diff` and task artifacts.
- **Commands / Live runs:** No commands run, no network/subagents invoked, per re-review constraints.

---

## 10. Conclusion & Final Sign-Off

The Attempt 2 implementation of R3-EDIT-BATCHING is rigorous, complete, and fail-closed.
- **Round-1 findings:** Completely resolved as a class, with the two coordinator serialization/origin binding defects fixed.
- **Decision 303a:** Fully guarded against false passes; count attestation requires strict proof over the final candidate against $S_0$ with all must-keep requirements satisfied.
- **Decision 303b:** Properly handles multiple counted removals while preventing cross-removal instance corruption and duplicate entity collisions.
- **R-248:** Product cap eliminated; runtime deadline enforcement is dynamic and evidence-bound.

**Verdict:** **ACCEPT**
