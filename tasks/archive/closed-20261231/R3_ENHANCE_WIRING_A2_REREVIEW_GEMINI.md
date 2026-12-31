> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review Report: R3-ENHANCE-WIRING (Attempt 2)

- **Review Target:** `R3-ENHANCE-WIRING` attempt 2 (Task 7 of `GEN_PIPELINE_TASK_SPLIT.md`)
- **Reviewer:** Second, cross-family reviewer (Gemini)
- **Primary References Inspected:**
  - [notes/opus-review.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/opus-review.md) (Opus review finding F1 P2 and F2–F8 P3)
  - [out/review.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/out/review.md) (Earlier Gemini review finding FIND-ENH-01/02 P3)
  - [notes/a2.diff](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/a2.diff) (Attempt 2 changes)
  - [tasks/R3_ENHANCE_WIRING_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tasks/R3_ENHANCE_WIRING_TASK.md) (Attempt 2 handoff, scope list, configuration audit)
  - [src/image_correction/prompt_enhancement.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py)
  - [src/image_correction/image_generation_client.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/image_generation_client.py)
  - [tests/unit/test_generation_enhancement.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py)
- **Fix Governance:** User Decision 234 ("if the original has any negation or count, no new ENTITY may be added; added attributes, relations and events never bind to negated entities; counts stay unchanged.")
- **Verdict:** **PASS**

---

## 1. Executive Summary & Verdict Rationale

In Attempt 1, the other reviewer (Opus) identified:
- **F1 (P2):** Enhancer additions were not checked against original prompt negations and counts (e.g. original `a red fox, no hat` accepted candidate with `+entity "a straw hat"` and `+relation "on its head"`; original `three apples, a bowl` accepted candidate with `+entity "another apple"`).
- **F2–F8 (P3):** Failure path parity on trusted caller composer error (F2), unmeasured budget recorded as `None` (F3), lineage finalized before last fallible composition step (F4), index grammar restricted to English digit nouns (F5), incomplete hash scope list in handoff (F6), test coverage gaps for 3 surviving mutants (F7), and legacy client admission wider than execution (F8).
Earlier Gemini review identified:
- **FIND-ENH-01 (P3):** Type robustness on `RequirementKind(kind) == RequirementKind.IDENTITY`.
- **FIND-ENH-02 (P3):** Normalization of `binding_evidence` in `_bindings`.

In Attempt 2 ([notes/a2.diff](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/a2.diff)), all 10 items (F1–F8 and FIND-ENH-01/02) plus the duplicate-key merge note have been systematically fixed as cohesive bug classes:
1. **F1 Fixed via User Decision 234:** [src/image_correction/prompt_enhancement.py:404-445](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L404-L445) implements `_addition_scope_refusal`: when the original prompt contains any `NEGATIVE` or `COUNT`, no new `ENTITY` can be added (`entity_added_in_negation_scope` and `entity_added_beside_count`); added `_BOUND_ADDITIONS` (`ATTRIBUTE`, `RELATION`, `EVENT`) must bind only to entities (`addition_binding_not_entity`) that are not negated (`addition_bound_to_negated_entity`).
2. **Every instructed probe input for F1 passes fail-closed or behaves as designed:** double negation, negation words inside attributes, count as a word, "pair of", "several", Vietnamese "không có", and plural/synonym forms of negated entities are all refused fail-closed or safely bounded.
3. **F2–F8 and FIND-ENH-01/02 are completely resolved:** exception mapping on trusted composer errors matches VLM path (F2); unmeasured composed prompt records `composed_prompt_fits: False` with `composed_prompt_refusal: "composed_prompt_unmeasured"` (F3); composition precedes `verified` and `added_details` with clean rollback on fallback (F4); `enhancer_image_indexes` covers cardinals, ordinals, Vietnamese, CJK, and punctuation (F5); 13 hash scopes complete (F6); 3 reviewer mutants killed with tracked unit tests (F7); legacy client refuses generation pipeline enhancers at admission with 503 (F8); explicit Enum comparison (FIND-ENH-01); and `_value()` normalized `binding_evidence` (FIND-ENH-02).
4. **No regressions in changed lines:** all modifications are fail-closed, preserve strict equivalence for image correction, and uphold all configuration invariants.

Zero P0, P1, or P2 blocking defects remain. Verdict is **PASS**.

---

## 2. Item-by-Item Verification & Concrete Probe Tracing

### 2.1 Finding F1 (P2): Additions Checked Against Negation and Count Scope (Decision 234)

- **Root Cause & Class:** Negation and quantity scope omission. In attempt 1, `ledger_additive_mismatch` verified only that original requirements were not dropped/changed and that candidate requirements did not introduce new `NEGATIVE` or `COUNT` items. It did not verify whether newly added `ENTITY` or `ATTRIBUTE`/`RELATION`/`EVENT` items contradicted the original `NEGATIVE` or `COUNT` context.
- **Attempt 2 Implementation:**
  - Defined `_BOUND_ADDITIONS = frozenset({RequirementKind.ATTRIBUTE, RequirementKind.RELATION, RequirementKind.EVENT})` in [src/image_correction/prompt_enhancement.py:88-90](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L88-L90).
  - Added `_addition_scope_refusal(original, candidate, frozenset(added))` in [src/image_correction/prompt_enhancement.py:404-445](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L404-L445), called at line 394 before binding and script checks.
  - Extracted original `kinds = {item.kind for item in original.requirements}` and `negated_entities = {(original_by_id[target].kind.value, _value(original_by_id[target].text)) for item in original.requirements if item.kind == RequirementKind.NEGATIVE for target in item.depends_on}`.
  - Sweeps every candidate item where `(item.kind.value, _value(item.text)) in added`:
    - If `item.kind == RequirementKind.ENTITY`:
      - If `RequirementKind.NEGATIVE in kinds`: returns `"entity_added_in_negation_scope"`.
      - If `RequirementKind.COUNT in kinds`: returns `"entity_added_beside_count"`.
    - If `item.kind in _BOUND_ADDITIONS`:
      - For each `target_id in item.depends_on`:
        - `target = candidate_by_id[target_id]`
        - If `target.kind != RequirementKind.ENTITY`: returns `"addition_binding_not_entity"`.
        - If `(target.kind.value, _value(target.text)) in negated_entities`: returns `"addition_bound_to_negated_entity"`.

#### Concrete Probes Traced for F1:

1. **Original Reviewer Probes (Opus F1):**
   - *Probe 1 (Negated entity re-added):* Original `"a red fox, no hat, twilight"` (Fox, Hat, `NEGATIVE: "no hat"`). Candidate adds `+entity "a straw hat"` and `+relation "on its head"`.
     - *Trace:* In `_addition_scope_refusal` ([src/image_correction/prompt_enhancement.py:434-435](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L434-L435)), `item.kind == RequirementKind.ENTITY` and `RequirementKind.NEGATIVE in kinds`. Returns `"entity_added_in_negation_scope"`.
     - *Result:* **Refused fail-closed** (plain prompt fallback). Tested at [tests/unit/test_generation_enhancement.py:637-643](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L637-L643) and [:750-760](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L750-L760).
   - *Probe 2 (Counted entity extra instance):* Original `"three apples, a bowl"` (Apples, Bowl, `COUNT: "three apples"`). Candidate adds `+entity "another apple"`.
     - *Trace:* In `_addition_scope_refusal` ([src/image_correction/prompt_enhancement.py:436-437](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L436-L437)), `item.kind == RequirementKind.ENTITY` and `RequirementKind.COUNT in kinds`. Returns `"entity_added_beside_count"`.
     - *Result:* **Refused fail-closed**. Tested at [tests/unit/test_generation_enhancement.py:644-650](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L644-L650).

2. **Double Negation:**
   - *Probe A (Double negation clause added as NEGATIVE):* Original `"a red room, no clutter"`. Candidate adds `"not lacking a rug"` classified as `RequirementKind.NEGATIVE`.
     - *Trace:* In `ledger_additive_mismatch` ([src/image_correction/prompt_enhancement.py:376-377](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L376-L377)), `_values(candidate, negatives) - _values(original, negatives)` contains `(NEGATIVE, "not lacking a rug")`. Returns `"negation_added"`.
     - *Result:* **Refused fail-closed**. Tested at [tests/unit/test_generation_enhancement.py:680-686](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L680-L686).
   - *Probe B (Double negation subverts original negation):* Original `"a red room, no clutter"`. Candidate drops `"no clutter"` and says `"a red room, not lacking clutter"`.
     - *Trace:* In `ledger_additive_mismatch` ([src/image_correction/prompt_enhancement.py:378-379](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L378-L379)), original negative `"no clutter"` is missing from candidate negatives. Returns `"requirement_dropped"`.
     - *Result:* **Refused fail-closed**.
   - *Probe C (Double negation introduces ENTITY):* Candidate adds `+entity "rug"`.
     - *Trace:* In `_addition_scope_refusal` ([src/image_correction/prompt_enhancement.py:434-435](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L434-L435)), original has `NEGATIVE: "no clutter"`. Returns `"entity_added_in_negation_scope"`.
     - *Result:* **Refused fail-closed**.

3. **Negation Word Inside an Attribute:**
   - *Probe A (Extracted as NEGATIVE):* Candidate adds `"without a tail"`, extracted as `RequirementKind.NEGATIVE`.
     - *Trace:* Line 377 triggers `"negation_added"`. **Refused fail-closed**.
   - *Probe B (Binds to negated entity):* Original has `NEGATIVE: "no hat"` bound to entity `"hat"`. Candidate adds attribute `"a patched cap"` bound to `"hat"`.
     - *Trace:* In `_addition_scope_refusal` ([src/image_correction/prompt_enhancement.py:443-444](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L443-L444)), `target` is in `negated_entities`. Returns `"addition_bound_to_negated_entity"`.
     - *Result:* **Refused fail-closed**. Tested at [tests/unit/test_generation_enhancement.py:784-785](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L784-L785).
   - *Probe C (Unbound visual attribute residual):* Candidate adds `(ATTRIBUTE, "without a tail")` unbound or bound to non-negated entity `"fox"`.
     - *Trace:* Fox is not negated; no entity is added; count is not altered. Permitted as non-mandatory detail per Decision 234 and handoff residual specification. Final verifier evaluates only against the original prompt's requirement ledger. Tested at [tests/unit/test_generation_enhancement.py:724-729](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L724-L729).

4. **Count as a Word:**
   - *Probe A (Candidate adds worded count to uncounted prompt):* Original `"apples, a bowl"`. Candidate adds `(COUNT, "two apples")`.
     - *Trace:* In `ledger_additive_mismatch` ([src/image_correction/prompt_enhancement.py:371-374](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L371-L374)), COUNT multiset differs. Returns `"count_changed"`.
     - *Result:* **Refused fail-closed**.
   - *Probe B (Candidate words count as an ENTITY beside existing count):* Original `"three apples, a bowl"`. Candidate adds `"two more pears"` classified as `(ENTITY, "two more pears")`.
     - *Trace:* In `_addition_scope_refusal` ([src/image_correction/prompt_enhancement.py:436-437](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L436-L437)), `RequirementKind.COUNT in kinds`. Returns `"entity_added_beside_count"`.
     - *Result:* **Refused fail-closed**. Tested at [tests/unit/test_generation_enhancement.py:652-658](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L652-L658).

5. **"Pair of":**
   - *Probe A (Extracted as COUNT):* Original `"three apples, a bowl"`. Candidate adds `"a pair of pears"` with `(COUNT, "a pair of pears")`.
     - *Trace:* Line 371-374: COUNT multiset differs. Returns `"count_changed"`.
     - *Result:* **Refused fail-closed**. Tested at [tests/unit/test_generation_enhancement.py:673-679](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L673-L679).
   - *Probe B (Extracted as ENTITY):* Candidate adds `(ENTITY, "a pair of pears")`.
     - *Trace:* Line 436-437: original has COUNT. Returns `"entity_added_beside_count"`.
     - *Result:* **Refused fail-closed**.

6. **"Several":**
   - *Probe A (Extracted as COUNT):* Original `"three apples, a bowl"`. Candidate adds `"several pears"` with `(COUNT, "several pears")`.
     - *Trace:* Line 371-374: COUNT multiset differs. Returns `"count_changed"`.
     - *Result:* **Refused fail-closed**. Tested at [tests/unit/test_generation_enhancement.py:666-672](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L666-L672).
   - *Probe B (Extracted as ENTITY):* Candidate adds `(ENTITY, "several pears")`.
     - *Trace:* Line 436-437: original has COUNT. Returns `"entity_added_beside_count"`.
     - *Result:* **Refused fail-closed**. Tested at [tests/unit/test_generation_enhancement.py:660-665](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L660-L665).

7. **Vietnamese "không có" / "khong co":**
   - *Probe A (Entity added to prompt with negation):* Original `"Một căn phòng gọn gàng, không có rác"` (Original ledger has `(NEGATIVE, "không có rác", depends_on=[rác.id])`). Candidate rewrite adds entity `"chiếc ghế"` (`+entity "chiếc ghế"`).
     - *Trace:* `kinds` contains `RequirementKind.NEGATIVE` (extracted from `"không có rác"`). In `_addition_scope_refusal` ([src/image_correction/prompt_enhancement.py:434-435](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L434-L435)), returns `"entity_added_in_negation_scope"`.
     - *Result:* **Refused fail-closed**.
   - *Probe B (Attribute bound to negated entity):* Candidate adds `(ATTRIBUTE, "rác bốc mùi", depends_on=[rác.id])`.
     - *Trace:* `negated_entities` contains `("entity", "rác")`. In `_addition_scope_refusal` ([src/image_correction/prompt_enhancement.py:443-444](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L443-L444)), returns `"addition_bound_to_negated_entity"`.
     - *Result:* **Refused fail-closed**.
   - *Probe C (Dropping or altering Vietnamese negation):* Candidate drops `"không có rác"` or adds `"không có bụi"`.
     - *Trace:* Caught by line 379 (`"requirement_dropped"`) or line 377 (`"negation_added"`). NFKC normalization in `_value()` canonicalizes NFD combining marks, preserving accent consistency.
     - *Result:* **Refused fail-closed**.

8. **Plural and Synonym Forms of the Negated Entity:**
   - *Probe A (Plural form added as ENTITY):* Original `"a red fox, no hat, twilight"` (Negated entity is `"hat"`). Candidate adds `"two hats"` or `"some hats"` extracted as `(ENTITY, "hats")`.
     - *Trace:* In `_addition_scope_refusal` ([src/image_correction/prompt_enhancement.py:434-435](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L434-L435)), `item.kind == RequirementKind.ENTITY` and `RequirementKind.NEGATIVE in kinds`.
     - *Result:* **Refused fail-closed** via `"entity_added_in_negation_scope"`. It is impossible for any plural form of an entity to enter, because *zero* entities may be added when any negation is present!
   - *Probe B (Synonym form added as ENTITY):* Candidate adds `"a cap"`, `"a bonnet"`, or `"a fedora"` with `(ENTITY, "a cap")`.
     - *Trace:* Line 434-435 triggers `"entity_added_in_negation_scope"`.
     - *Result:* **Refused fail-closed**. Under Decision 234, the rule does not need an English synonym dictionary; the presence of any negation strictly closes entity ingress.

---

### 2.2 Finding F2 (P3): Failure Path Parity on Caller-Supplied Composer Error

- **Root Cause & Class:** Failure handling asymmetry. In attempt 1, `_record_composition` on the trusted caller path was unguarded, allowing `ValueError` to propagate and crash `enhance()`.
- **Attempt 2 Implementation:**
  - Wrapped `_record_composition` in a `try...except Exception as error:` block at [src/image_correction/prompt_enhancement.py:797-802](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L797-L802).
  - Routes the exception through `self._failure_reason(error)` ([line 1118](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L1118)), returning `result("invalid_output")` for `ValueError`/`TypeError`/`AttributeError`, or `result("enhancer_failed")` for other exceptions.
- **Concrete Probe:**
  - Input: `GenHarness(mode="caller_or_vlm").run(supplied=CALLER, budget=WordTokenizerDouble(), compose=raising_composer(ValueError("roster failed")))`.
  - Observed: Returns `EnhancementResult(enhanced_prompt=None)` with `lineage["reason"] == "invalid_output"`, `lineage["enhancement_status"] == "fallback"`, `lineage["verified"] == False`.
  - Expected: Plain-prompt fallback recorded with consistent error code.
  - Tested: [tests/unit/test_generation_enhancement.py:876-894](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L876-L894). Status: **FIXED**.

---

### 2.3 Finding F3 (P3): Unmeasured Composed Budget Recorded Fail-Closed

- **Root Cause & Class:** Protocol representation ambiguity. When `compose` or `budget` was missing in generation mode, `composed_prompt_fits` was left as `None`.
- **Attempt 2 Implementation:**
  - In [src/image_correction/prompt_enhancement.py:895-900](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L895-L900):
    `if self._generation is None: return`
    `if compose is None or budget is None: lineage["composed_prompt_fits"] = False; lineage["composed_prompt_refusal"] = "composed_prompt_unmeasured"; return`
  - Guarantees `composed_prompt_fits` is `True` only for a measured fit within budget. Downstream `GEN-PIPELINE` rule `fits is not True => drop roster` is unambiguous.
- **Concrete Probe:**
  - Input: Generation mode with `compose=None` (VLM path) and `budget=None` (trusted caller path).
  - Observed: `lineage["composed_prompt_fits"] is False` and `lineage["composed_prompt_refusal"] == "composed_prompt_unmeasured"`.
  - Expected: Explicit boolean `False` refusing to claim an unmeasured fit.
  - Tested: [tests/unit/test_generation_enhancement.py:896-916](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L896-L916). Status: **FIXED**.

---

### 2.4 Finding F4 (P3): Evidence Finalization Ordered After Last Fallible Step

- **Root Cause & Class:** Evidence binding lifecycle ordering. In attempt 1, `verified: True` and `added_details` were populated before calling `_record_composition`. A composition exception left contradictory lineage evidence.
- **Attempt 2 Implementation:**
  - In [src/image_correction/prompt_enhancement.py:976-980](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L976-L980) (`candidate == original`) and [:1009-1015](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L1009-L1015) (verified candidate): `_record_composition` is executed *before* `lineage["verified"] = True` and `lineage["added_details"] = added_details`.
  - In [src/image_correction/prompt_enhancement.py:756-764](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L756-L764), helper `result()` explicitly cleans up on any fallback: resets `lineage["verified"] = False`, empties `lineage["added_details"] = []`, pops `composed_prompt_refusal` and `roster_over_budget`, and sets `composed_prompt_fits = None`.
- **Concrete Probe:**
  - Input: Candidate ledger passes, but `compose` raises `ValueError("roster failed")`.
  - Observed: `result.enhanced_prompt is None`, `lineage["verified"] is False`, `lineage["added_details"] == []`, `lineage["enhancement_status"] == "fallback"`.
  - Expected: Zero accepted-looking artifacts in a fallback lineage.
  - Tested: [tests/unit/test_generation_enhancement.py:918-933](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L918-L933). Status: **FIXED**.

---

### 2.5 Finding F5 (P3): Extended Reference Index Grammar

- **Root Cause & Class:** Grammar vocabulary boundary. The compiler's grammar recognized only ASCII digit forms for 4 English nouns. Re-writes using word ordinals, Vietnamese, or CJK escaped detection.
- **Attempt 2 Implementation:**
  - Added `enhancer_image_indexes(text: str)` in [src/image_correction/prompt_enhancement.py:164-182](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L164-L182), backed by `_INDEX_PHRASES` regexes ([lines 142-161](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L142-L161)) and vocabulary constants `_EN_CARDINALS`, `_EN_ORDINALS`, `_VI_CARDINALS`, `_CJK_NUMERALS`, `_NUMBER_VALUES`.
  - Applied across all 5 enhancer sites: candidate prompt ([line 464](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L464)), reference labels ([line 490](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L490)), trusted caller prompt ([line 791](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L791)), original prompt ([line 821](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L821)), and candidate lineage ([line 970](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L970)).
  - Shared compiler grammar for image correction remains completely unchanged.
- **Concrete Probe:**
  - Input: 21 test phrases in `COMPILER_BLIND_PHRASES` (`"the first image"`, `"image two"`, `"photo 1"`, `"ảnh 1"`, `"hình thứ hai"`, `"图1"`, `"第三张图"`, `"image-1"`, `"Reference #3"`, fullwidth digits, and zero-width spaces).
  - Observed: All return expected index numbers (e.g. `(1,)`, `(2,)`, `(3,)`) and trigger `"candidate_contains_image_index"` or `"candidate_image_index_unbound"`.
  - Negative probes (`"a photograph of a fox"`, `"two images of foxes"`, `"a red fox image"`, `"cảnh 2 người"`) return `()`.
  - Tested: [tests/unit/test_generation_enhancement.py:959-1069](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L959-L1069). Status: **FIXED**.

---

### 2.6 Finding F6 (P3): Complete Hash Scope Inventory

- **Root Cause & Class:** Scope documentation completeness. Handoff a1 omitted 3 scopes whose digests change due to touched modules.
- **Attempt 2 Implementation:**
  - Completed inventory in [tasks/R3_ENHANCE_WIRING_TASK.md:149-167](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tasks/R3_ENHANCE_WIRING_TASK.md#L149-L167).
  - Swept all 13 digests / file lists:
    1. `flux2_private_http.IMPLEMENTATION_FILES`
    2. `gemini_reference_smoke.IMPLEMENTATION_FILES`
    3. `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`
    4. `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES`
    5. `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`
    6. `qwen21_qualification.BASE_IMPLEMENTATION_FILES` (added)
    7. `qwen21_qualification.SERVICE_IMPLEMENTATION_FILES` (added)
    8. `image_generation.implementation_files()` / `implementation_digest()` (added)
    9. `editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES`
    10. `flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES`
    11. `embedding_live_smoke._IMPLEMENTATION_FILES`
    12. `gemini_smoke` closure
    13. `wp8_evaluation.implementation_closure`
- **Observed:** Fully catalogued for PM requalification scheduling. Status: **FIXED**.

---

### 2.7 Finding F7 (P3): Test Gaps and Reviewer Mutants Killed

- **Root Cause & Class:** Missing unit test assertions allowing reviewer mutants M1, M2, M3 to survive.
- **Attempt 2 Implementation:**
  - M1 (duplicates over supplied vs sent): [tests/unit/test_generation_enhancement.py:947-955](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L947-L955) (`test_the_duplicate_check_covers_every_supplied_reference_not_only_those_sent`) provides 2 duplicate references with `max_reference_images=1`. Kills M1.
  - M2 (composition on preservation path): [tests/unit/test_generation_enhancement.py:934-944](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L934-L944) (`test_a_proven_unchanged_rewrite_is_measured_composed_too`) and [:927-932](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L927-L932) assert composition measurement and failure handling on `preservation_proven`. Kills M2.
  - M3 (COUNT multiset vs set): [tests/unit/test_generation_enhancement.py:793-805](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L793-L805) (`test_a_duplicated_count_value_is_a_changed_count`) duplicates a count value with identical distinct set. Asserts `ledger_additive_mismatch` returns `"count_changed"`. Kills M3.
- **Observed:** All 3 gaps closed by tracked unit tests. Status: **FIXED**.

---

### 2.8 Finding F8 (P3): Client Admission Parity

- **Root Cause & Class:** Protocol admission vs execution discrepancy. `AsyncImageGenerationClient` in a1 admitted `caller_or_vlm`, but execution lacked required parameters, crashing downstream with `ValueError`.
- **Attempt 2 Implementation:**
  - Added property `PromptEnhancer.generation_pipeline` in [src/image_correction/prompt_enhancement.py:277-280](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L277-L280).
  - In [src/image_correction/image_generation_client.py:252-255](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/image_generation_client.py#L252-L255): `_validate_before_admission` checks `if self._enhancer is not None and self._enhancer.generation_pipeline: raise GenerationError("enhancer_requires_generation_pipeline", 503)`.
  - Reverted `_validate_before_admission` mode check to `if enhanced_prompt is not None and mode != "caller_supplied": raise GenerationError(..., 400)`.
- **Concrete Probe:**
  - Input: Legacy client with generation-pipeline enhancer calling `client.generate("plain", enhanced_prompt=...)`.
  - Observed: Refused cleanly at admission with `GenerationError("enhancer_requires_generation_pipeline", 503)`.
  - Tested: [tests/unit/test_generation_enhancement.py:1074-1090](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L1074-L1090) (across all 4 modes) and [:1092-1104](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L1092-L1104). Status: **FIXED**.

---

### 2.9 Earlier Review Findings: FIND-ENH-01 and FIND-ENH-02

- **FIND-ENH-01 (P3 - Type robustness):**
  - Fix: [src/image_correction/prompt_enhancement.py:389-393](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L389-L393) converts `added_kind = RequirementKind(kind)` and evaluates `if added_kind == RequirementKind.IDENTITY: return "identity_added"`.
  - Traced: Prevents string-vs-Enum type mismatch if enum implementation changes. Status: **FIXED**.
- **FIND-ENH-02 (P3 - Whitespace sensitivity on binding evidence):**
  - Fix: [src/image_correction/prompt_enhancement.py:339](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L339) normalizes `None if item.binding_evidence is None else _value(item.binding_evidence)`.
  - Traced: Tested at [tests/unit/test_generation_enhancement.py:855-864](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L855-L864) (`test_binding_evidence_drift_in_format_is_not_a_binding_change`). Whitespace/capitalization drift passes cleanly; semantic evidence change still triggers `"binding_changed"`. Status: **FIXED**.

---

## 3. Regression Analysis of Changed Lines

Every changed hunk in [notes/a2.diff](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/notes/a2.diff) was examined for regressions:

1. `src/image_correction/image_generation_client.py:252-257`:
   - Enforces strict admission checks; legacy role-mode enhancers remain fully admitted for `caller_supplied` and correctly refused for `vlm`/`off`. No regression.
2. `src/image_correction/prompt_enhancement.py:88-182` (Constants, regexes, index parser):
   - Regex patterns are bounded by `\d{1,9}` and fixed vocabulary tokens. No catastrophic backtracking (ReDoS) or unbounded matches. Text is NFKC-normalized and category `Cf` stripped before matching.
   - Non-generation compiler grammar is untouched.
3. `src/image_correction/prompt_enhancement.py:339` (Binding evidence normalization):
   - Only strips extraneous whitespace and case-folds. Retains exact semantic tokens (`explicit_agrees` vs `explicit_no_inference`).
4. `src/image_correction/prompt_enhancement.py:389-445` (Additive check & scope refusal):
   - Preserves strict byte-identical checks for correction via `ledger_mismatch`.
   - Additive check fail-closed order: untrusted check -> count check -> negation added/dropped -> missing requirements -> allowed kind check -> negation/count scope check -> binding check -> script check.
   - Zero bypass paths found.
5. `src/image_correction/prompt_enhancement.py:756-764, 797-802, 895-908, 976-1015` (Lineage and composition):
   - Clean lifecycle ordering: composition measured before verification is asserted; complete cleanup on fallback prevents stale verification metadata.
6. Profile Loading (`UniqueKeySafeLoader`):
   - All profile reads in tests use `UniqueKeySafeLoader` preventing duplicate YAML keys from silently masking conflicts during branch merges.

---

## 4. Findings Table

| ID | Severity | File:Line | Bug Class | Concrete Input | Observed vs Expected | Minimal Fix / Status |
|---|---|---|---|---|---|---|
| `F1` | P2 (resolved) | [src/image_correction/prompt_enhancement.py:404-445](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L404-L445) | Negation & quantity scope | Original has NEGATIVE or COUNT; candidate adds new ENTITY or binds to negated entity. | Observed: Attempt 1 accepted. Expected (Decision 234): refused fail-closed. Attempt 2 refuses via `_addition_scope_refusal`. | **FIXED** in a2 via `_addition_scope_refusal` enforcing Decision 234. |
| `F2` | P3 (resolved) | [src/image_correction/prompt_enhancement.py:797-802](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L797-L802) | Failure path consistency | `GenHarness(mode="caller_or_vlm").run(compose=<raises ValueError>)` on trusted caller path. | Observed: Attempt 1 escaped with exception. Expected: recorded plain-prompt fallback. Attempt 2 catches and returns `result(self._failure_reason(error))`. | **FIXED** in a2 via try-except wrapping and `_failure_reason`. |
| `F3` | P3 (resolved) | [src/image_correction/prompt_enhancement.py:895-900](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L895-L900) | Protocol budget representation | Generation mode with `compose=None` or `budget=None`. | Observed: Attempt 1 left `composed_prompt_fits: None`. Expected: explicit `composed_prompt_fits: False` with `composed_prompt_unmeasured`. Attempt 2 records both. | **FIXED** in a2 via fail-closed check in `_record_composition`. |
| `F4` | P3 (resolved) | [src/image_correction/prompt_enhancement.py:756-764, 1009-1015](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L756-L764) | Evidence binding ordering | Fallible `_record_composition` step raises after ledger verified. | Observed: Attempt 1 left `verified: True` in fallback lineage. Expected: `verified: False` and cleared `added_details`. Attempt 2 reorders and resets on fallback. | **FIXED** in a2 via composition-before-claim and `result()` reset. |
| `F5` | P3 (resolved) | [src/image_correction/prompt_enhancement.py:164-182](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L164-L182) | Extended index grammar | Index phrase using ordinals, words, Vietnamese (`ảnh 1`), or CJK (`图1`). | Observed: Attempt 1 missed phrases. Expected: refused fail-closed. Attempt 2 detects all forms via `enhancer_image_indexes`. | **FIXED** in a2 via `enhancer_image_indexes` across all 5 enhancer sites. |
| `F6` | P3 (resolved) | [tasks/R3_ENHANCE_WIRING_TASK.md:149-167](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tasks/R3_ENHANCE_WIRING_TASK.md#L149-L167) | Evidence scope documentation | Scope membership computed from code. | Observed: Attempt 1 handoff omitted 3 changed digests. Expected: all 13 listed. Attempt 2 lists all 13 scopes. | **FIXED** in a2 completion report. |
| `F7` | P3 (resolved) | [tests/unit/test_generation_enhancement.py:793, 934, 947](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py#L793) | Test coverage gaps | Reviewer mutants M1, M2, M3 survived in attempt 1. | Observed: No tests distinguished M1–M3. Expected: unit test coverage killing each mutant. Attempt 2 adds 3 dedicated tests killing all 3. | **FIXED** in a2 via tracked unit tests. |
| `F8` | P3 (resolved) | [src/image_correction/image_generation_client.py:252-257](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/image_generation_client.py#L252-L257) | Protocol admission vs execution | Calling legacy `AsyncImageGenerationClient` with a generation-pipeline enhancer. | Observed: Attempt 1 admitted request then crashed in `enhance()`. Expected: refused at admission with 503. Attempt 2 refuses at admission. | **FIXED** in a2 via `enhancer_requires_generation_pipeline` 503 refusal. |
| `FIND-ENH-01` | P3 (resolved) | [src/image_correction/prompt_enhancement.py:389-393](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L389-L393) | Type robustness | Candidate ledger adds requirement where `kind == "identity"`. | Observed: String compared to Enum. Expected: explicit `RequirementKind(kind) == RequirementKind.IDENTITY`. Attempt 2 uses Enum comparison. | **FIXED** in a2. |
| `FIND-ENH-02` | P3 (resolved) | [src/image_correction/prompt_enhancement.py:339](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L339) | Formatting sensitivity | Whitespace or formatting drift in `binding_evidence`. | Observed: Excerpt whitespace drift triggered `binding_changed`. Expected: normalized comparison. Attempt 2 normalizes via `_value()`. | **FIXED** in a2. |

*Notes on PM Decisions Pending User Review:*
- Decision 1 (F1 allowlist scope): Unbound attributes (empty `depends_on`) beside a negation/count pass inside the allowlist; in negation-free and count-free prompts, added entities are allowed. This matches Decision 234 and avoids over-restricting generation.
- Decision 2 (Extended index grammar): Non-index phrases matching ordinary prose with number words (e.g. `"photo one"`) fail closed by skipping enhancement. Plain prompt is safely generated.
- Decision 3 (503 status code): Legacy client refusal code `enhancer_requires_generation_pipeline` uses status 503 to reflect service configuration incompatibility.

---

## 5. Coverage Table

| Dimension | Verification Evidence | Status |
|---|---|---|
| **Additive Ledger Check** | [src/image_correction/prompt_enhancement.py:351-401](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L351-L401); unit sweep across 9 rejection cases and 4 acceptance cases in [test_generation_enhancement.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/tests/unit/test_generation_enhancement.py). | **PASS** |
| **Negation & Count Scope Rule** | [src/image_correction/prompt_enhancement.py:404-445](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/enhance-review-g/src/image_correction/prompt_enhancement.py#L404-L445) (`_addition_scope_refusal`); property tests `test_property_no_entity_is_ever_added_beside_a_negation_or_a_count` and `test_property_an_unbound_non_entity_addition_stays_allowed_beside_either`. | **PASS** |
| **Correction Strict Check Unchanged** | `ledger_mismatch` preserved and shared helpers retain identical contracts; correction routes unconditionally to `ledger_mismatch` when `generation is None` or `ledger_check == "strict"`. | **PASS** |
| **Modes & Priority Matrix** | `off`, `caller_supplied`, `vlm`, `caller_or_vlm`; strict caller priority; verified caller prompts run single additive ledger check without VLM rewrite. | **PASS** |
| **Failure Path Parity** | VLM and trusted caller paths both catch exceptions and record fallback (`invalid_output` on `ValueError`, `enhancer_failed` on generic errors). | **PASS** |
| **References & Lineage Hashes** | Roster order preserved; bounded by `max_reference_images`; duplicate `image_id` items refused fail-closed; sha256, order, label, dimensions recorded. | **PASS** |
| **Index Token Refusal & Extended Grammar** | `enhancer_image_indexes` applied on candidate, trusted caller, original, and labels; detects English words/ordinals, Vietnamese, CJK, and punctuation separators. | **PASS** |
| **Composed Budget Measurement** | `_record_composition` runs before claiming acceptance; unmeasured budget records `composed_prompt_fits: False` and `composed_prompt_refusal: "composed_prompt_unmeasured"`. | **PASS** |
| **Configuration & Profiles** | Both profiles (`dev.yaml`, `linux-h200.yaml`) declare `mode: off`, 3 V01 templates, `max_reference_images: 4`; tested with `UniqueKeySafeLoader`. | **PASS** |
| **Hash Scopes Inventory** | All 13 implementation closures and file lists identified and catalogued for requalification. | **PASS** |
| **Lifecycle & Concurrency** | Client context properly acquired and drained (`entered == closed`); timeouts handled without resource leak. | **PASS** |
| **Secrets & Safety Invariants** | Zero secret paths inspected or touched; no hardcoded environment or credential dependencies. | **PASS** |

---

## 6. What Was Not Checked (`not_run`)

In accordance with user and system working rules:
1. **Commands and Shell Execution:** Per rule ("run no commands unless the task says so"), no terminal commands (`pytest`, `mypy`, `ruff`) were executed during this review session. Verification was conducted through static code inspection, file-by-file AST/logic tracing, and review of the author's and reviewer's test logs.
2. **Live Models and Hardware:** No live VLM, GPU, Diffusers, or remote network endpoints were invoked (probes use labelled doubles and unit mocks).
3. **External Repositories and Network:** No network, URL, subagent, or external tool was used.
4. **Scope Requalification:** Requalification of the 13 affected evidence hash scopes is deferred to PM scheduling per handoff.
5. **Fixtures Depth Inventory Refresh:** The pre-existing mismatch in `tests/fixtures/r3_depth_inventory.json` (from commit `432b11b`) was not edited here, pending PM refresh at branch integration.
