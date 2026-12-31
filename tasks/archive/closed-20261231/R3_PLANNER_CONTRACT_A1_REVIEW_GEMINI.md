> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Single-Pass Review: R3 Planner Contract Implementation

**Reviewer:** Independent Reviewer (Gemini family, fresh first reviewer)  
**Date:** 2026-10-11  
**Target Branch:** `r3-planimpl-20261011` (base `ba8e1954`)  
**Scope:** `notes/R3_PLANNER_CONTRACT_TASK.md`, `notes/delta.diff`, `notes/stat.txt`, and authoritative sources under `notes/files/` (`requirement_ledger.py`, `requirement_planner.py`, `REQUIREMENT_PLANNER.md`, `requirement-planner.md`, `R3_PLANNER_CONTRACT_DESIGN.md`, `R3_PLANNER_CONTRACT_PREMORTEM_GEMINI.md`).  
**Rules Applied:** AGENTS.md / CLAUDE.md sections 1-13, Decision 265, Decision 236, Decision 189.

---

## 1. Executive Summary and Verdict

The implementation attempts to close the catch-all false-pass vulnerability from Contract v2 by enforcing atomic-only excerpt coverage (`excerpt_units <= max_atomic_excerpt_units`), relaxing binding from exact equality to superset containment, bumping `LEDGER_CONTRACT_VERSION` from `"2"` to `"3"`, and adding a bounded (0 or 1) repair attempt for a Claude primary planner.

While version migration fails closed appropriately and basic gap accounting is strictly enforced, the implementation contains critical flaws that block release:
1. **Broken Few-Shot Indexing and Syntax in Prompt V12 (P1):** Compacting `_PLANNER_SYSTEM_TEXT` created an indexed example where index 5 was omitted and index 6 became self-referential (`"on a stone shelf" relation [0,6]`), which directly triggers `planner_binding_self` and `planner_binding_target_kind` schema failures if imitated by an LLM, alongside doubled quotes `""SOUP""` that break excerpt matching.
2. **Cartesian Over-Binding under Superset Rule (P1):** Permitting arbitrary same-segment external entities without a fan-out cap allows a model to bind every attribute to every entity in the segment, yielding a TRUSTED ledger with cross-contaminated, contradictory visual obligations.
3. **Non-Monotonic Repair Monopolization (P1):** A repair attempt can silently drop granular attribute, count, or negative requirements present in Attempt 1 by coarsening them into atomic multi-word entity chunks ($\le 4$ units), producing a TRUSTED ledger that loses critical prompt obligations.
4. **Sham Tests in Test Suite (P2):** Tests claiming to verify quantity, quoted text, pronouns, repeated entities, and repair requirement drops in `test_planner_contract_v3.py` actually tested replies where 50–80% of prompt tokens were omitted as uncovered gaps, rather than testing complete atomic replies with the semantic defect present.
5. **Physical Scene Entity Extraction from Quoted Text (P2):** Signage text inside quotes can be decomposed into physical scene entities and bound to an identity requirement, yielding a TRUSTED ledger that inverts negative signage (e.g. `"NO SMOKING"`) into a physical scene requirement for the prohibited entity.

**Verdict: RETURN (Blocked by P1 and P2 findings)**

---

## 2. Coverage Matrix

| Dimension / Class | Status | Details / Evaluation |
|---|---|---|
| **Negation outside atomic excerpts (NEG-01..05)** | **Mixed (Finding 2, 4)** | Excerpts $> 4$ units correctly fail closed (`words_uncovered` / gap threshold). However, absorbed negation in $\le 4$ unit attributes (`"with no logos"`) yields a TRUSTED ledger with positive attribute typing; `test_negation_rows_never_reach_trusted` masks this by omitting gap words. |
| **Quantity outside atomic excerpts (NEG-04)** | **Defect (Finding 2, 4)** | Quantifiers in $\le 4$ unit entity spans (`"Three red apples"`) yield a TRUSTED ledger with zero `COUNT` requirements, completely bypassing downstream SAM count verification. |
| **Quoted text & signage (BIND-04)** | **Defect (Finding 5)** | Quoted signage tokens can be extracted as physical scene entities and bound under superset rules without failing validation. |
| **Pronouns & repeated entities (BIND-02, 03)** | **Defect (Finding 4)** | Symmetrical entity attribute swaps and inverted pronoun resolutions pass superset containment $\emptyset \subseteq \{target\}$ as TRUSTED. |
| **Unicode (NFC/NFD, diacritics, CJK, Eszett)** | **Clean** | `excerpt_units >= _alnum_runs` prevents fullwidth Latin unit undercounting. Mismatched NFD/Eszett excerpts fail excerpt location and fail closed to `NEEDS_REVIEW`. |
| **Substring & excerpt ambiguity (UNI-02)** | **Clean** | `excerpt_is_ambiguous` enforces fail-closed `binding_ambiguous` on binding endpoints. Non-binding endpoints fail closed via gap accounting if mismatched. |
| **Superset over-binding (BIND-01)** | **Defect (Finding 2)** | Unbounded fan-out allows Cartesian over-binding of all attributes to all entities without blocking trust. |
| **Ledger version migration (VER-01..03)** | **Clean** | Legacy v1 and v2 ledgers decode with `upgraded_from_version` set and unconditionally force `coverage_verdict: needs_review`. `_trusted(ledger)` strictly rejects any ledger where `upgraded_from_version is not None`. |
| **Repair loop bounds & accounting (REP-01..04)** | **Defect (Finding 3)** | Execution is strictly bounded ($\le 1$ call, Claude primary only). However, the repair loop lacks monotonicity: a repair dropping granular requirements from Attempt 1 is certified as TRUSTED if atomic coverage is met. |
| **Configuration, hidden defaults & overrides** | **Clean** | `repair_attempts` in `{0, 1}` strictly validated. `max_atomic_excerpt_units` is required with no hidden Python default; override tests verify verdict flipping. |
| **Prompt V12 text & illustrations** | **Defect (Finding 1)** | Compaction caused broken array index gaps (missing index 5, self-referential relation at index 6) and doubled double-quotes `""SOUP""`. |

---

## 3. Itemized Findings (P0–P3)

### Finding 1: Prompt V12 System Text Contains Broken Few-Shot Indexes (Index Gap & Self-Reference) and Doubled Double-Quotes
- **Severity:** **P1 (Blocking)**
- **File:Line:** [`src/image_correction/requirement_planner.py:1087-1094`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/planimpl-review/src/image_correction/requirement_planner.py#L1087-L1094) (delta diff lines 525–534) and [`prompts/vlm/requirement-planner.md:13`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/planimpl-review/prompts/vlm/requirement-planner.md#L13)
- **Bug Class:** Broken Few-Shot Prompt Specification / Schema Trap
- **Concrete Prompt & Reply:**
  - *Prompt System Text in code:*
    ```text
    Illustrations, not to copy (segment 7, in order): "A tall glass vase with three red tulips on a stone shelf, no water inside." gives "A tall glass vase" entity 0; "tall" attribute [0]; "three red tulips" entity 2; "three" count [2]; "with" relation [0,2]; "a stone shelf" entity 6; "on a stone shelf" relation [0,6]; "no water inside" negative [0]. Segment 8 'A chalkboard menu shows the word "SOUP" beside two potted ferns.' gives "A chalkboard menu" entity 0; "the word" entity 1; "shows" event [0,1]; '""SOUP"" identity [1]; "two potted ferns" entity 4; "two" count [4]; "beside" relation [0,4].
    ```
  - *Model reply copying illustration structure in order for segment 7:*
    ```json
    {
      "contract_version": "3",
      "requirements": [
        {"segment": 7, "kind": "entity", "excerpt": "A tall glass vase"},
        {"segment": 7, "kind": "attribute", "excerpt": "tall", "depends_on": [0]},
        {"segment": 7, "kind": "entity", "excerpt": "three red tulips"},
        {"segment": 7, "kind": "count", "excerpt": "three", "depends_on": [2]},
        {"segment": 7, "kind": "relation", "excerpt": "with", "depends_on": [0, 2]},
        {"segment": 7, "kind": "entity", "excerpt": "a stone shelf"},
        {"segment": 7, "kind": "relation", "excerpt": "on a stone shelf", "depends_on": [0, 6]},
        {"segment": 7, "kind": "negative", "excerpt": "no water inside", "depends_on": [0]}
      ]
    }
    ```
- **Observed vs Expected:**
  - *Observed:* In the prompt illustration, the author dropped intermediate items (`"glass"`, `"red"`, `"stone"`) to save tokens, but failed to renumber consecutive array indexes. The items in order occupy array indexes 0, 1, 2, 3, 4, 5, 6, 7. Item `"a stone shelf"` is at array index 5, but the prompt labels it `entity 6`. Item `"on a stone shelf"` is at array index 6, but its dependency is specified as `[0, 6]`. Target `6` is a self-reference to the relation itself! This triggers `planner_binding_self` and `planner_binding_target_kind` validation errors. Furthermore, line 532 renders literal `""SOUP""` with doubled double quotes, which causes `excerpt_not_found` when matched against `"SOUP"`.
  - *Expected:* All few-shot examples must be mathematically and syntactically valid against wire v4 validation rules, with consecutive zero-based array indexing and exact string quoting.
- **Impact:** Models imitating the runtime prompt's few-shot examples will produce self-referential relations and invalid target types, causing immediate schema repair failures and ledger rejections.
- **Minimal Fix:** Update `_PLANNER_SYSTEM_TEXT` in [`src/image_correction/requirement_planner.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/planimpl-review/src/image_correction/requirement_planner.py) and [`prompts/vlm/requirement-planner.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/planimpl-review/prompts/vlm/requirement-planner.md):
  1. Fix Segment 7 indexing to consecutive array indexes:
     `"A tall glass vase" entity 0; "tall" attribute [0]; "three red tulips" entity 2; "three" count [2]; "with" relation [0,2]; "a stone shelf" entity 5; "on a stone shelf" relation [0,5]; "no water inside" negative [0].`
  2. Fix Segment 8 quoting: replace `""SOUP""` with `"\"SOUP\""` or single-quoted `'SOUP'`.
- **Sibling Forms:** Any prompt compaction that drops array elements without recalculating dependent array offset pointers.

---

### Finding 2: Cartesian Over-Binding under Superset Rule Yields Corrupted TRUSTED Ledgers (BIND-01)
- **Severity:** **P1 (Blocking)**
- **File:Line:** [`src/image_correction/requirement_ledger.py:759-768`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/planimpl-review/src/image_correction/requirement_ledger.py#L759-L768) and [`src/image_correction/requirement_ledger.py:387-390`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/planimpl-review/src/image_correction/requirement_ledger.py#L387-L390)
- **Bug Class:** Unbounded Graph Fan-Out / False Certification
- **Concrete Prompt & Reply:**
  - *Prompt:* `"A green mug and a yellow plate on a wooden desk."`
  - *Reply:*
    ```json
    {
      "contract_version": "3",
      "requirements": [
        {"segment": 0, "kind": "entity", "excerpt": "A green mug"},
        {"segment": 0, "kind": "entity", "excerpt": "a yellow plate"},
        {"segment": 0, "kind": "entity", "excerpt": "a wooden desk"},
        {"segment": 0, "kind": "attribute", "excerpt": "green", "depends_on": [0, 1, 2]},
        {"segment": 0, "kind": "attribute", "excerpt": "yellow", "depends_on": [0, 1, 2]},
        {"segment": 0, "kind": "attribute", "excerpt": "wooden", "depends_on": [0, 1, 2]},
        {"segment": 0, "kind": "relation", "excerpt": "on a wooden desk", "depends_on": [0, 1, 2]}
      ]
    }
    ```
- **Observed vs Expected:**
  - *Observed:* Because `"green"` contains no entity in its span, `inferred = set()`. Under superset binding (`inferred.issubset(set(dependencies))`), `set() <= {0, 1, 2}` evaluates to `True`. The ledger status is `COMPLETE` and verdict is `TRUSTED`. The ledger records that the mug is green, yellow, and wooden; the plate is green, yellow, and wooden; and the desk is green, yellow, and wooden.
  - *Expected:* The contract must enforce a maximum external fan-out bound (at most 1 entity target for unary attributes and counts unless the excerpt itself spans multiple entities). Unconstrained Cartesian product binding across unrelated entities must be rejected or marked `NEEDS_REVIEW`.
- **Impact:** Contaminated requirement graphs are passed to downstream prompt enhancement and reference keyword generation (`auto_reference_keywords._query`), injecting irrelevant or contradictory attributes into reference retrieval queries and verification passes. PM Decision 5 rejected this without addressing the generation poisoning vector.
- **Minimal Fix:** In `resolve_planner_payload` and `validate_complete_graph`, enforce that for `RequirementKind.ATTRIBUTE` and `RequirementKind.COUNT`, `len(item.depends_on) <= max(1, len(inferred))`.
- **Sibling Forms:** Quantifier items binding to every entity in a scene (e.g. `"three"` bound to mugs, plates, and desks).

---

### Finding 3: Non-Monotonic Repair Reply Drops Valid Obligations from Attempt 1 while Reaching TRUSTED Status (REP-01)
- **Severity:** **P1 (Blocking)**
- **File:Line:** [`src/image_correction/requirement_planner.py:682-706`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/planimpl-review/src/image_correction/requirement_planner.py#L682-L706)
- **Bug Class:** Non-Monotonic State Replacement / Evasion in Repair Loop
- **Concrete Prompt & Reply:**
  - *Prompt:* `"A vintage red sports coupe."`
  - *Attempt 1 (NORMAL):*
    ```json
    {
      "contract_version": "3",
      "requirements": [
        {"segment": 0, "kind": "entity", "excerpt": "sports coupe"},
        {"segment": 0, "kind": "attribute", "excerpt": "vintage", "depends_on": [0]},
        {"segment": 0, "kind": "attribute", "excerpt": "red", "depends_on": [99]}
      ]
    }
    ```
    *(Attempt 1 fails with `planner_binding_unbound` on target 99).*
  - *Attempt 2 (REPAIR):*
    ```json
    {
      "contract_version": "3",
      "requirements": [
        {"segment": 0, "kind": "entity", "excerpt": "A vintage red"},
        {"segment": 0, "kind": "entity", "excerpt": "sports coupe"}
      ]
    }
    ```
- **Observed vs Expected:**
  - *Observed:* In Attempt 2, the model evades binding errors by coarsening its segmentation into two atomic chunks: `"A vintage red"` (3 units $\le 4$) and `"sports coupe"` (2 units $\le 4$). All prompt tokens are covered in spans $\le 4$ units. The repaired ledger is completely valid, status is `COMPLETE`, and verdict is `TRUSTED`. The fine-grained attribute requirements `"vintage"` and `"red"` from Attempt 1 are permanently lost.
  - *Expected:* When Attempt 2 settles, the service must verify that semantic requirement kinds present in Attempt 1 were not dropped or coarsened away. If requirement granularity degrades, the ledger must not be certified as `TRUSTED` (`CoverageVerdict.NEEDS_REVIEW`).
  - *Note on Task Claim:* The task report claimed: *"The repair replays the full contract on the new reply, so a repair that drops a requirement is never trusted."* This claim is demonstrably false when the dropped requirements are coarsened into multi-word atomic entity spans.
- **Impact:** Evasive LLMs can bypass repair feedback by discarding attribute, count, and negative requirements and emitting only coarse noun chunks, successfully securing a `TRUSTED` ledger devoid of mandatory constraints.
- **Minimal Fix:** In `RequirementPlannerService._plan_admitted`, compare the requirement kinds and counts between Attempt 1 and Attempt 2. If Attempt 2 has fewer dependent requirements (`attribute`, `count`, `negative`, `relation`) than Attempt 1, refuse `CoverageVerdict.TRUSTED` and require review.
- **Sibling Forms:** Dropping negation particles by absorbing them into atomic entity spans during repair.

---

### Finding 4: Test Suite Employs Sham Fixtures That Mask Pre-Mortem Failure Classes
- **Severity:** **P2 (Blocking)**
- **File:Line:** [`tests/unit/test_planner_contract_v3.py:1331-1376`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/planimpl-review/tests/unit/test_planner_contract_v3.py#L1331-L1376) and [`tests/unit/test_planner_contract_v3.py:1523-1536`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/planimpl-review/tests/unit/test_planner_contract_v3.py#L1523-L1536)
- **Bug Class:** Vacuous Test / Gap Conflation
- **Concrete Test Cases:**
  1. `test_quantity_row_never_reaches_trusted`: Prompt is `"Exactly three red apples in a bowl."`. Reply fixture only provides `[("three red apples", "entity", None)]`. The tokens `"Exactly"` and `"in a bowl"` are omitted.
  2. `test_unicode_rows_fail_closed`: Prompt is `"Một tách cà phê nóng"`. Reply fixture only provides `[("tách", "entity", None), ("cà phê", "entity", None)]`. The tokens `"Một"` and `"nóng"` are omitted.
  3. `test_quoted_text_and_pronoun_and_repeated_entity_rows_fail_closed`: Prompt is `"A sign that says \"no entry\" above a door."`. Reply fixture only provides `[("sign", "entity", None)]`.
  4. `test_rep_repair_that_drops_a_requirement_is_not_trusted`: Attempt 2 drops `"on a stone shelf, no water inside"` entirely.
- **Observed vs Expected:**
  - *Observed:* Every one of these tests asserts `not is_trusted(result)`. However, they fail exclusively because 50% to 80% of prompt tokens were simply omitted from the fixture, triggering `words_uncovered` and gap threshold rejections. They do NOT test the actual pre-mortem classes:
    - Quantifier absorbed into an atomic entity span covering all words (NEG-04).
    - NFD combining characters matching NFC prompt text (UNI-01).
    - Signage text inverted into physical entities (BIND-04).
    - Pronoun / symmetrical entity inversion (BIND-02, BIND-03).
    - Repair dropping requirements while covering all words (REP-01).
  - *Expected:* Tests must construct complete atomic covers satisfying `excerpt_units <= 4` that embody the semantic defect, demonstrating whether the contract actually detects and blocks the vulnerability.
- **Impact:** False sense of security in contract test coverage; real regressions in semantic typing and binding are untested.
- **Minimal Fix:** Rewrite these tests with complete atomic excerpt fixtures where all words are covered, verifying behavior against the semantic rules rather than relying on trivial uncovered gap failures.
- **Sibling Forms:** Testing input validation by passing an empty string rather than boundary-violating inputs.

---

### Finding 5: Physical Scene Entity Extraction from Quoted Typographical Signage (BIND-04)
- **Severity:** **P2 (Blocking)**
- **File:Line:** [`src/image_correction/requirement_ledger.py:749-768`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/planimpl-review/src/image_correction/requirement_ledger.py#L749-L768) and [`src/image_correction/requirement_ledger.py:898-908`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/planimpl-review/src/image_correction/requirement_ledger.py#L898-L908)
- **Bug Class:** Scope Inversion / Signage Literal Pollution
- **Concrete Prompt & Reply:**
  - *Prompt:* `A cafe door with a sign stating "NO SMOKING".`
  - *Reply:*
    ```json
    {
      "contract_version": "3",
      "requirements": [
        {"segment": 0, "kind": "entity", "excerpt": "A cafe door"},
        {"segment": 0, "kind": "entity", "excerpt": "a sign stating"},
        {"segment": 0, "kind": "entity", "excerpt": "SMOKING"},
        {"segment": 0, "kind": "identity", "excerpt": "\"NO SMOKING\"", "depends_on": [2]},
        {"segment": 0, "kind": "relation", "excerpt": "with a sign stating", "depends_on": [0, 1]}
      ]
    }
    ```
- **Observed vs Expected:**
  - *Observed:* `"SMOKING"` is located as a 1-unit entity span (offset 36..43). `"\"NO SMOKING\""` is located as a 2-unit identity span (offset 32..45) strictly containing `"SMOKING"`. `inferred = {2}`. Dependency `[2]` satisfies superset binding. All words are covered in $\le 4$ unit excerpts. Ledger status is `COMPLETE` and verdict is `TRUSTED`. The ledger now mandates a physical scene entity for `"SMOKING"`.
  - *Expected:* Tokens enclosed in quotation marks designate graphic identity text, not physical scene assets. Extracting a physical entity from inside quoted identity spans must be rejected or routed to `NEEDS_REVIEW`.
- **Impact:** Negative signage (e.g. `"NO SMOKING"`, `"NO PETS"`) is inverted into positive physical scene obligations (e.g. generating smokers or pets in the scene).
- **Minimal Fix:** In `resolve_planner_payload`, refuse `kind: entity` for any span that is strictly contained within an `identity` item's quoted text span.
- **Sibling Forms:** Extracting `"PETS"` as an entity from `"NO PETS ALLOWED"`.

---

### Finding 6: Missing Defensive Upper Bound in `resolve_planner_payload` and `assess_coverage`
- **Severity:** **P3 (Non-blocking)**
- **File:Line:** [`src/image_correction/requirement_ledger.py:668-669`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/planimpl-review/src/image_correction/requirement_ledger.py#L668-L669) and [`src/image_correction/requirement_ledger.py:887-888`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/planimpl-review/src/image_correction/requirement_ledger.py#L887-L888)
- **Bug Class:** Boundary Check Inconsistency
- **Concrete Prompt & Reply:** Directly calling `assess_coverage(..., max_atomic_excerpt_units=1000)` does not raise a `ValueError`.
- **Observed vs Expected:** The functions validate `max_atomic_excerpt_units < 1`, but do not enforce the contract upper limit of 64 specified in `RequirementPlannerSettings`.
- **Impact:** Test helpers and programmatic consumers can pass unbounded values, accidentally disabling atomic coverage enforcement.
- **Minimal Fix:** Add `or max_atomic_excerpt_units > 64` to the parameter validation check.
- **Sibling Forms:** `min_blocking_uncovered_run_units` lacking upper-bound guard.

---

## 4. Assessment of PM Decisions Pending User Review

1. **PM Decision 1 (Ledger bump to "3" with forced downgrade on decode):** **ACCEPTED.** Fully sound, fails closed, verified by `test_v2_ledger_is_forced_to_review_with_a_marker`.
2. **PM Decision 2 (`words_uncovered` no longer excused by `non_visual`):** **ACCEPTED.** Essential for agreement with `assess_coverage`.
3. **PM Decision 3 (Claude repair fires on complete-but-untrusted ledger):** **ACCEPTED.** Matches the goal of fixing coverage rejections.
4. **PM Decision 4 (Lifetime role budget accounting vs per-job ceiling):** **ACCEPTED.** Correct reading of the codebase; primary Claude calls are evaluation-purpose reserves, whereas decision 236 per-job cap of 3 strictly governs fallback escalation.
5. **PM Decision 5 (Rejection of external target fan-out cap):** **REJECTED.** As proven in Finding 2, omitting a fan-out cap allows complete Cartesian over-binding to pass as `TRUSTED`. A fan-out cap of 1 for unary attributes/counts is necessary.
6. **PM Decision 6 (Rejection of UNI-03 and neutral-word lexicon):** **ACCEPTED.** `_alnum_runs` guarantees full-width Latin words cannot undercount units; neutral word list violates CLAUDE.md section 10 keyword prohibition.
7. **PM Decision 7 (Fixture atomic limit adjustments):** **ACCEPTED WITH RESERVATION.** Acceptable for historical unit tests, but live fixtures must use production settings.
8. **PM Decision 8 (Prompt V12 compaction):** **REJECTED.** Compaction introduced broken array index references (missing index 5, self-referential relation at index 6) and doubled double-quotes `""SOUP""` (Finding 1). Must be corrected before deployment.

---

## 5. Review Conclusion

The changes introduce the core atomic coverage check and ledger contract version 3 migration cleanly, but the pull request cannot be accepted in its current state. The runtime prompt text in `_PLANNER_SYSTEM_TEXT` contains broken few-shot indexes that will trap models into self-referential schema errors, superset binding admits Cartesian attribute over-binding, the repair loop allows models to evade requirements by coarsening segmentation, and several critical pre-mortem classes were tested with vacuous fixtures.

**Final Recommendation:** **RETURN** for resolution of P1 and P2 findings.
