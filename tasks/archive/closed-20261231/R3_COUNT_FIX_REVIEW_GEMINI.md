> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Code Review Report: R3-COUNT-FIX Attempt 1

**Reviewer:** Independent Reviewer (Gemini model family, second high-risk reviewer)  
**Date:** 2026-10-13  
**Target:** R3-COUNT-FIX Attempt 1 (`notes/attempt1.diff`, `tasks/R3_COUNT_FIX_TASK.md`, base `14442f04`)  
**Scope:** F1 (Count Observation Verifier), F4 (Final-Count Attestation Lifting G17), F3 (Count Reseed Option), and F2 split boundary  
**Verdict:** **RETURN** (P2 defect with concrete wrong result: false pass on comparable count bound with unstated or out-of-range requested count)

---

## 1. Executive Summary

This review evaluated Attempt 1 of `R3-COUNT-FIX` against the requirements in `notes/brief.md`, `tasks/R3_COUNT_FIX_PREMORTEM_GEMINI.md`, `tasks/DECISIONS_INDEX.md` (decisions 278, 282, 295), and `docs/note/N087-count-surplus-deficit-support.md`.

### Key Review Inquiries Addressed
1. **False Passes:**
   - **Can any count verdict pass on unknown, malformed, out-of-range, contradicted or untyped readings?**
     **YES (Defect Found, P2).** In `count_observation.py:537-540`, `count_check_status()` checks `stated = observation.form in _COMPARABLE and observation.requested is not None`. When a verifier selects a comparable form (`CountBound.EXACT`, `CountBound.AT_LEAST`, or `CountBound.AT_MOST`) but returns `requested_number: "none"` or an out-of-range integer (> 999 or negative, which `_wire_count` converts to `None`), `stated` evaluates to `False`. Consequently, the direction match check (`observation.direction is not CountDirection.MATCH`) is bypassed, and the check returns `RequirementStatus.SATISFIED` on requirement text without `Nd` digits (e.g. "three apples", "five cats", or unreadable punctuated numerals "1,000").
   - **Can F4 lift the count gate without the opt-in?**
     **NO.** F4 is strictly fail-closed: `_count_attested()` requires `automatic_count_pass == "count_verified"`. Every committed profile leaves it absent (`None`), where it behaves as `completed_unverified_only`. Setting it outside automatic mode is rejected by configuration validation.
   - **Can F3 hide a non-count failure, escape the deadline, or combine with resume?**
     **NO.** `_count_only_miss()` verifies that no other check failed, caps are empty, all reference identities matched, no uncertainties exist, and every missed check is a typed count surplus or deficit. Deadline shares and remaining wall-clock time are guarded before starting each round, and combining with `interruption_policy: resume` is rejected both at configuration validation and runtime refusal.
2. **Scope Narrowing (Word Numerals):**
   - Word numerals ("three", "ba", "пять") are treated as unreadable by `add_counts.numeral_values`, so `is_typed()` returns `False`.
   - Inspection of `add_counts.py`, `generation_keyword_gate.py`, and `observation_audit.py` confirms that **no existing reader in the workspace parses word numerals into integers**. `_CARDINAL_WORDS` and `_VIETNAMESE_CARDINALS` in `generation_keyword_gate.py` are reference-safety denylist token sets without integer mappings, omit languages such as Russian and Thai, and do not handle compounds.
   - Under decision 282d and decision 130 fail-closed allowlist principles, treating word numerals as untyped is a **truthful limit**, not an unapproved narrowing. Ordinary qualitative verification is retained, while automated F4 attestation and F3 reseeding fail closed.
3. **The F2 Split:**
   - No delivered code or configuration in F1, F3, or F4 assumes F2 exists. `_count_attested` only inspects content-introducing edits (ADD/placement), and `count_shortfall_only` operates on independent diffusion candidate re-generation.
4. **Configuration Audit, JSON Depth, Evidence Hash Scopes, & Docs:**
   - All 12 operational values and retained literals are classified correctly. `_count_attested` is inventoried in `r3_depth_inventory.json` with `MAX_STORED_JSON_DEPTH`. All 4 evidence hash scopes list `count_observation.py`. Stale evidence is cataloged with 5 concrete requalification steps.

---

## 2. Findings Table

| ID | Severity | File:Line | Exact Input or Path | Observed vs Expected | Impact | Minimal Fix | Evidence Class |
|---|---|---|---|---|---|---|---|
| **F-01** | **P2** | [`src/image_correction/count_observation.py:537-540`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countfix-rev-g/src/image_correction/count_observation.py#L537-L540)<br>[`src/image_correction/verification_contracts.py:1376-1383`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countfix-rev-g/src/image_correction/verification_contracts.py#L1376-L1383) | Requirement text lacking Arabic digits (e.g. "three apples", "five cats", "several dogs", or unreadable punctuated numerals like "1,000"). Verifier VLM emits `requested_form: "exactly"` (or "at least"/"at most"), `requested_number: "none"` (or > 999 or negative), `counted: 1`, `answer: "yes - clearly shown"`. | **Observed:** `_wire_count` produces `requested = None`. `compare_count` returns `direction = CountDirection.UNKNOWN`. `count_check_status` sets `stated = observation.form in _COMPARABLE and observation.requested is not None` (evaluates to `False`). The match check is bypassed and the function returns `RequirementStatus.SATISFIED`. In `RequirementCheck.require_consistent_count`, validation passes because `count.direction` is `UNKNOWN` (not in `{SURPLUS, DEFICIT}`). Candidate verification passes as `SATISFIED`.<br>**Expected:** A comparable bound (`exact`, `at_least`, `at_most`) requires an affirmative requested integer to compare against. If `requested` is `None` (missing, out-of-range, or negative), the bound cannot be verified; `count_check_status` must demote `SATISFIED` to `RequirementStatus.UNVERIFIABLE`. `RequirementCheck.require_consistent_count` must reject `status == SATISFIED` if `count.direction is not CountDirection.MATCH` for comparable bounds. | **False Pass:** A candidate image with any arbitrary count (e.g. 1 apple) passes visual verification for a comparable count requirement ("three apples") if the VLM emits `"none"` or an out-of-range integer for `requested_number`. Violates F1 Verification Trichotomy & Bounded Integer Invariant. | In `count_observation.py:537-539`:<br>```python\nif observation.form in _COMPARABLE:\n    if observation.requested is None or observation.direction is not CountDirection.MATCH:\n        return RequirementStatus.UNVERIFIABLE\n```<br>In `verification_contracts.py:1378-1383`:<br>```python\nif (\n    count is not None\n    and self.status is RequirementStatus.SATISFIED\n    and (\n        count.observed is None\n        or (count.form in _COMPARABLE and count.direction is not CountDirection.MATCH)\n        or count.direction in {CountDirection.SURPLUS, CountDirection.DEFICIT}\n    )\n):\n    raise ValueError("a satisfied count check must have a matching observed count")\n``` | `reasoned` (full path traced) |
| **F-02** | **P3** | [`src/image_correction/count_observation.py:464-471`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countfix-rev-g/src/image_correction/count_observation.py#L464-L471) | Prompt or requirement containing word numerals ("five apples", "ba con mèo", "пять яблок"). | **Observed:** `is_typed()` returns `False` because `add_counts.numeral_values` reads only `Nd` digit runs and Han numerals. F3 count reseed and F4 final-count attestation never engage.<br>**Expected / Analysis:** Brief item 2 inquiry. No reader in `add_counts.py`, `generation_keyword_gate.py`, or `observation_audit.py` converts multilingual words to numbers. Under decision 282d and decision 130, fail-closed refusal of unverified word numerals is a **truthful limit**, not an unprincipled narrowing. Logged as "PM decision pending user review". | Word numerals do not trigger automated attestation (F4) or reseeding (F3). Preserves fail-closed boundary until a qualified word numeral reader is built. | None for attempt 1. Maintain PM decision pending user review in `tasks/STATUS.md` and `tasks/R3_COUNT_FIX_TASK.md`. | `reasoned` |
| **F-03** | **P3** | [`tests/unit/test_count_observation.py:2840-2852`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countfix-rev-g/tests/unit/test_count_observation.py#L2840-L2852) | `test_a_satisfied_answer_stands_only_on_a_consistent_count` fixture table. | **Observed:** Table tests `("three", CountBound.EXACT, 3, 3, RequirementStatus.SATISFIED)` and `("three", CountBound.EXACT, 3, 4, RequirementStatus.UNVERIFIABLE)`, but lacks a test case for `("three", CountBound.EXACT, None, 3)`.<br>**Expected:** Table should include test verifying that `CountBound.EXACT` with `requested=None` evaluates to `UNVERIFIABLE`. | Missing test case masked Finding F-01. | Add test row: `("three", CountBound.EXACT, None, 3, RequirementStatus.UNVERIFIABLE)`. | `reasoned` |

---

## 3. Review Coverage Table

| Dimension | Scope & Invariants Evaluated | Findings & Evidence | Status |
|---|---|---|---|
| **1. Correctness & Verification Semantics** | Evaluated trichotomy of `CountBound` (EXACT, AT_LEAST, AT_MOST, UNQUANTIFIED, RELATIVE), direction, delta, and `count_check_status`. Tested monotone status demotion (SATISFIED -> UNVERIFIABLE only). | **F-01:** `count_check_status` fails to demote comparable bounds when `requested is None`. | **FAIL (Finding F-01)** |
| **2. False Passes & Gate Invariants** | Checked unknown counts (`observed is None`), out-of-range counts (> 999, negative), malformed JSON/types, and contradiction with readable text numerals. | `_wire_count` catches out-of-range integers and tokens; however, out-of-range `requested` bypasses match check due to F-01. | **FAIL (Finding F-01)** |
| **3. Authorization & F4 Final-Count Attestation** | Evaluated `_count_attested()` in `candidate_coordinator.py`. Verified route qualification check (`count_verified`), trusted live provenance, candidate digest binding, exclusion of global edits, checking of every COUNT item, and requirement that all content-introducing edits bind to a matched COUNT item. | Verified fail-closed: undeclared routes keep G17; editor-placed ADD avoids double count; manual mode preserves human review. | **PASS** |
| **4. Lifecycle & F3 Reseed** | Evaluated `count_shortfall_only()` and `_count_reseed()` in `generation_pipeline.py`. Checked deadline-share bounds (`deadline_share * job_seconds`), wall-clock margin (`_remaining < round_seconds`), candidate limits (`MAX_CANDIDATES_PER_JOB`), CSPRNG disjoint seed generation (`_reseed_first_seed`), refusal of cloud generators, and refusal under `interruption_policy: resume`. | All lifecycle and deadline invariants verified. Reseed candidates undergo standard acceptance ranking and never overwrite caps. | **PASS** |
| **5. Multilingual & Scope Narrowing** | Examined `add_counts.py`, `generation_keyword_gate.py`, and `observation_audit.py` for word numeral readers. Analyzed whether treating word numerals as untyped is a P2 narrowing. | **F-02:** Confirmed no existing reader parses word numerals. Classified as a truthful fail-closed limit consistent with decision 282d. | **PASS (Truthful Limit)** |
| **6. The F2 Split Boundary** | Verified that F1, F3, and F4 contain no implicit dependencies or runtime calls assuming F2 (automatic REMOVE-k) exists. | No code, schema, config, or test references F2 implementation. Clean split confirmed. | **PASS** |
| **7. Security, Secrets, & JSON Depth** | Verified parser safety across all new decode points. Checked `loads_bounded` with `MAX_STORED_JSON_DEPTH` in `_count_attested`. Checked `tests/fixtures/r3_depth_inventory.json`. | Parse site inventoried with `loads_bounded` and `_reject_duplicate_keys`. No credential access or leak points. | **PASS** |
| **8. Evidence Hash Scopes & Manifests** | Checked implementation file scope manifests across `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, and `qwen21_qualification.py`. | All 4 scopes include `count_observation.py`. Manifest staling properly recorded. | **PASS** |
| **9. Configuration Audit & Literals** | Audited all 12 rows of the configuration table in `tasks/R3_COUNT_FIX_TASK.md`. Verified strict types (`StrictBool`, `StrictInt`, `StrictFloat`, `Literal`). Checked that profiles leave new features absent. | Every literal classified (`configurable`, `safety-bound`, `protocol-bound`, `artifact-bound`). No hidden deployment literals. | **PASS** |
| **10. Documentation & Task State** | Inspected `prompts/README.md`, `configs/README.md`, example YAMLs, `tasks/R3_COUNT_FIX_TASK.md`, stale evidence inventory, and pre-mortem mappings. | All doc rows updated. 10/10 pre-mortem items accounted for. 10/10 mutants killed. Handoff contains all required sections. | **PASS** |

---

## 4. Verdict and Next Steps

**Verdict:** **RETURN**

### Required Action for Attempt 2:
1. **Fix Finding F-01 in `src/image_correction/count_observation.py`:**
   Update `count_check_status()` so that if `observation.form in _COMPARABLE`, the check demotes to `RequirementStatus.UNVERIFIABLE` whenever `observation.requested is None` or `observation.direction is not CountDirection.MATCH`.
2. **Harden `src/image_correction/verification_contracts.py`:**
   In `RequirementCheck.require_consistent_count()`, ensure that any comparable count bound (`CountBound.EXACT`, `CountBound.AT_LEAST`, `CountBound.AT_MOST`) with status `RequirementStatus.SATISFIED` strictly requires `count.direction is CountDirection.MATCH`.
3. **Add Regression Tests:**
   Add unit tests in `test_count_observation.py` confirming that comparable count forms with `requested=None` (or negative / out-of-range integer) fail closed to `RequirementStatus.UNVERIFIABLE`, even when requirement text contains no Arabic digits.
