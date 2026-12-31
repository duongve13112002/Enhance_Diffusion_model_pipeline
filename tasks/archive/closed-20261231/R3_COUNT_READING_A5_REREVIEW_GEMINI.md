> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review Report: R3-COUNT-READING Attempt 5 (Round 2)

**Commit / Base:** Delta from Attempt 4 (`a4698db3`) to Attempt 5 (`notes/delta.diff`)  
**Reviewer Family:** Independent re-reviewer from another model family (Gemini)  
**Scope:** High-risk count verification, delta re-review for false-pass prevention in image correction pipeline  
**Date:** 2026-10-13  
**Verdict:** **ACCEPT**

---

## 1. Prior Findings Resolution Table

| Finding ID | Origin & Summary | Attempt 5 Implementation & Location | Verification Path | Status |
|---|---|---|---|---|
| **F-A4-REV-01** / **Opus F-A4-1** | Verifier's source count $M$ was not cross-checked against independent stored SAM count; a verifier misreading $M$ in $M - k$ could falsely pass an invalid/over-removal. | `count_removal.py:358-409` (`stored_removal_source`), `count_removal.py:434-450` (`removal_attested`), and `candidate_coordinator.py:1570-1576`. | Revalidates stored `plural_candidates[region]` with `PluralCandidateApproval` via `validate_json_bounded`; requires verifier `count.source == stored` where `stored == len(candidate_ids)` for the identical region, requirement ID, and $k$. | **CLOSED / FIXED** |

---

## 2. Check 1: The Fix Holds as a Class

**Question:** Can any $M \pm k$ result pass without the verifier's $M$ equal to an independent stored SAM count for the same region, requirement, and $k$?

**Finding:** **No.** The fix holds strictly across the entire bug class.

### Class Audit by Failure Variant:
1. **Missing Counts:**
   - *Missing stored `evidence` payload / not a dictionary:* Handled at [count_removal.py:368](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-a5-rerev-g/src/image_correction/count_removal.py#L368); `stored_removal_source` returns `None`. `removal_attested` returns `False`, requirement is excluded from `matched`, $G17$ holds (`PLACEMENT_FINAL_COUNT_REQUIRED`), preventing pass.
   - *Missing `plural_candidates` or missing `binding.region_id`:* Handled at [count_removal.py:370-372](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-a5-rerev-g/src/image_correction/count_removal.py#L370-L372); returns `None`. Fails closed.
   - *Missing `count_selection` sub-object:* Handled at [count_removal.py:384](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-a5-rerev-g/src/image_correction/count_removal.py#L384); returns `None`. Fails closed.
   - *Missing verifier `count.source`:* Handled at [count_removal.py:406](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-a5-rerev-g/src/image_correction/count_removal.py#L406); `count.source == stored` evaluates to `False` (since `stored` is an integer).
2. **Malformed Counts:**
   - *Non-schema or malformed approval payload:* Revalidated with `validate_json_bounded(PluralCandidateApproval, ..., max_depth=MAX_STORED_JSON_DEPTH)`. Any Pydantic `ValidationError`, `TypeError`, or `ValueError` (including `JsonDepthError`) is trapped at [count_removal.py:380](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-a5-rerev-g/src/image_correction/count_removal.py#L380), returning `None`.
   - *Duplicate candidate IDs or non-list `candidate_ids`:* Rejected by `PluralCandidateApproval` schema validator during revalidation; returns `None`.
   - *NaN / infinity injection:* `json.dumps(..., allow_nan=False)` forbids `NaN` and `Infinity`.
3. **Other-Region Counts:**
   - *Keyed under region A but internally declares region B:* Checked at [count_removal.py:383](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-a5-rerev-g/src/image_correction/count_removal.py#L383) (`approval.region_id != binding.region_id`); returns `None`.
   - *Evidence present for region A, but edit binding belongs to region B:* `binding.region_id not in plural` returns `None`.
4. **Other-Requirement Counts:**
   - *Selection belongs to requirement $q_2$ but checked against $q_1$:* Checked at [count_removal.py:385](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-a5-rerev-g/src/image_correction/count_removal.py#L385) (`selection.requirement_id != requirement_id`); returns `None`.
5. **Other-$k$ Counts:**
   - *Stored approval selected $k_1$ but requirement/edit asks $k_2$:* Checked at [count_removal.py:386](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-a5-rerev-g/src/image_correction/count_removal.py#L386) (`selection.selection_count != binding.removed`); returns `None`.
   - *Verifier text asks $k_1$ but plan selection has $k_2$:* `attested_change(text, count, binding.entities) == -binding.removed` fails; returns `False`.
6. **Stale Counts / Replay:**
   - Stored authorizations are strictly fetched from `self._store.authorization_for_job_route(job_id, route.service_id)` and verified against `decision.candidate_retained_sha256 == provenance.candidate_sha256`. Cross-job or cross-route contamination fails.
7. **Complete Removal ($M = k$, remaining $= 0$):**
   - In [count_observation.py:143](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-a5-rerev-g/src/image_correction/count_observation.py#L143), `expected_total` requires `1 <= total <= COUNT_VALUE_MAX`. When $M = k$, `total = 0`, so `expected_total` returns `None`. `attested_change` returns `None`. A complete wipeout of objects is an absence rather than a count, correctly enforcing the $T2$ prerequisite $M > k$.

---

## 3. Check 2: "Add N more" Is Unverifiable on Every Path

**Question:** Confirm that relative additions ("Add N more") cannot pass and remain unverifiable on every path.

**Verification:**
1. **Generation Path:**
   - In generation mode (`generation=True`), no SOURCE image exists. The count reading logic refuses relative forms and leaves them untyped / unverifiable (`N087:10`).
2. **Edit Path (F1 Observation):**
   - In [observation_verify.py:593-598](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-a5-rerev-g/src/image_correction/observation_verify.py#L593-L598):
     ```python
     if (
         kind is RequirementKind.COUNT
         and index in sources
         and status is RequirementStatus.SATISFIED
     ):
         status = RequirementStatus.UNVERIFIABLE
     ```
     Any relative COUNT item carrying a SOURCE reading (`index in sources`) is demoted from `SATISFIED` to `UNVERIFIABLE`. Thus, even on standard edit plans not gated by G17, the candidate cannot pass automated checks.
3. **F4 Attestation Gate:**
   - In [candidate_coordinator.py:1553-1554](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-a5-rerev-g/src/image_correction/candidate_coordinator.py#L1553-L1554):
     ```python
     if binding.source:
         return False
     ```
     Any COUNT requirement with `binding.source == True` (relative change) immediately causes `_count_attested` to return `False`. F4 never attests a relative COUNT item.
4. **Diagnostic Stage:**
   - Pinned by `tests/unit/test_vlm_diagnostic.py:1283`: `validator(reply).recommendation.value == "review"` (never "accept").

---

## 4. Check 3: Implementer Questions (m, n, o)

| Item | Proposal / Rule | Analysis & Mechanism | Impact Classification |
|---|---|---|---|
| **(m)** | Bare Vietnamese "bỏ" is dropped from removal verbs in `CHANGE_FORMS["vi"]`; only compounds ("bỏ đi", "bỏ bớt", "loại bỏ", "xóa bỏ") read as removal. | In Vietnamese, bare "bỏ" frequently means "put into / add" ("bỏ 2 viên đá vào cốc" = put 2 ice cubes into cup). Treating bare "bỏ" as removal (-1) was a severe risk for false passes / opposite-direction edits. Dropping it means prompts using bare "bỏ" return `None` (untyped). | **Fails closed** and **narrows scope (P2)**. It completely **eliminates a false-pass risk** present in Attempt 4. |
| **(n)** | In Russian, German, Spanish, Portuguese, Italian, and French, written "one" requires a partitive marker (`_PARTITIVES`, e.g., "der", "von den", "из", "de las", "des", etc.) before the noun to read as 1. | Where languages lack agreement checking between article and noun (e.g., "ein Tassen mehr"), written "one" without partitive was prone to false matches on plural nouns. Restricting written "one" to partitive constructions ("eine der Tassen") causes natural singulars ("Entferne eine Tasse", "eine Tasse mehr") to read as `None` (unverifiable). Digits ("Entferne 1 Tasse") continue to read normally. | **Fails closed** and **narrows scope (P2)**. It **does not risk a false pass** (conservative rejection). |
| **(o)** | Evaluating the same rule for English ("remove one of the cups" vs. "remove one cup" / "remove one cups"). | In English, "remove one cups" still reads -1 because English was not added to `_PARTITIVES`. Extending (n) to English would cause grammatical singulars like "remove one cup" to become unverifiable. Since English entity matching checks noun stems and requires $M$ vs. $M-1$ verification against SAM, reading "one cups" as -1 does not cause a false pass. | Current implementation: **does not risk a false pass**; extending the rule to English would **fail closed** and **narrow scope (P2)**. |

---

## 5. Check 4: Regression Audit of Changed Lines

A line-by-line review of all modified files in `notes/delta.diff` was conducted:

1. **`src/image_correction/candidate_coordinator.py`:**
   - Lines 1454-1459, 1500, 1553-1554, 1570-1576: Safe lookups, bounded revalidation, strict fail-closed early returns. All variables (`evidence`, `binding`, `stored`) strictly typed and checked.
2. **`src/image_correction/count_claims.py`:**
   - Lines 930, 944: Clean removal of bare "bỏ".
   - Lines 1088-1117: `_PARTITIVES` mapping and `_change_value` implementation correctly check `rest` for partitive prefixes via `_opened`. Non-partitive languages (en, vi, id, etc.) and digit numerals remain unaffected.
3. **`src/image_correction/count_observation.py`:**
   - Lines 140-143: `expected_total` enforced `1 <= total <= COUNT_VALUE_MAX`. Cleanly prevents 0-instance total passes.
4. **`src/image_correction/count_removal.py`:**
   - Lines 270, 318-320: `CountBinding` carries `region_id`.
   - Lines 358-409: `stored_removal_source` strictly bounds depth to `MAX_STORED_JSON_DEPTH`, revalidates `PluralCandidateApproval`, catches all parse/type errors.
   - Lines 434-450: `removal_attested` requires exact equality between verifier's `count.source` and SAM `stored`.
5. **`src/image_correction/observation_verify.py`:**
   - Lines 593-598: Explicit F1 demotion of relative COUNT items to `UNVERIFIABLE`.
6. **`src/image_correction/verification_contracts.py` & `src/image_correction/visual_verifier.py`:**
   - Disambiguation of `LegacyVisualRevision` ("V06") wire constant from prompt call protocol. Clean and non-breaking.
7. **Documentation & Fixtures:**
   - `docs/note/N087-count-surplus-deficit-support.md`, `docs/verification.md`, `implementation-notes.md`, `prompts/README.md`, `tasks/R3_COUNT_READING_TASK.md`: Documentation aligns with implementation.
   - `tests/fixtures/r3_depth_inventory.json`: Registered bounded entry point for `stored_removal_source`.

---

## 6. Review Coverage Table

| Dimension | Checked | Status | Notes |
|---|---|---|---|
| **Correctness & Class Invariant** | Yes | Clean | Verifier $M$ cross-checked against stored SAM candidate count; relative COUNT refused. |
| **Edge & Failure Paths** | Yes | Clean | Missing/malformed evidence, region/req/$k$ mismatch, and $M=k$ wipeouts fail closed. |
| **Security & Parser Boundaries** | Yes | Clean | JSON depth bounded by `MAX_STORED_JSON_DEPTH`; `validate_json_bounded` registered in depth inventory. |
| **Evidence & Provenance Binding** | Yes | Clean | Authorization bound to job/route; `candidate_retained_sha256` validated; `SOURCE_REVISIONS` enforced. |
| **Configuration Audit** | Yes | Clean | No unvalidated literals; `automatic_count_pass` remains off/absent across all profiles. |
| **Lifecycle & State Transitions** | Yes | Clean | $G17$ held whenever attestation fails. |
| **Test Quality & Properties** | Yes | Clean | Hypothesis property `test_property_a_t2_pass_shows_the_stored_m_minus_k` verifies if-and-only-if binding. |
| **Documentation & Sync** | Yes | Clean | Note N087, verification guide, implementation notes, and prompt catalog updated. |

---

## 7. Findings & Verdict

- **Blocking Findings (P0 - P2):** None.
- **Non-blocking Findings (P3 / Observations):** None.
- **Verdict:** **ACCEPT**
