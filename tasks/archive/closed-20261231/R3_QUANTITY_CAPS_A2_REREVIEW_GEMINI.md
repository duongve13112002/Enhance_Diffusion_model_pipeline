> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Re-Review Report: R3-QUANTITY-CAPS (User Decision 278, Phase 2 Attempt 2)

**Reviewer:** Second Reviewer (Independent Model Family, Round 2 of 2, Delta Only)  
**Date:** 2026-10-11  
**Target Delta:** Git diff `9b4493c3..ab83462b` (Branch `r3-qcaps`, Attempt 2)  
**Context & Inputs:** `notes/R3_QUANTITY_CAPS_TASK.md` (including Attempt 2 section), `notes/R3_QUANTITY_CAPS_A1_REVIEW_CLAUDE.md` (Round 1 Claude Opus review), `notes/R3_QUANTITY_CAPS_A1_REVIEW_GEMINI.md` (Round 1 Gemini review), `notes/delta.diff`, and full source under `src/` and `tests/`.  
**Overall Disposition:** **ACCEPT** (All Round 1 findings verified resolved as a class with siblings; zero blocking P0–P2 issues; zero regressions; zero unsound edit authorizations).

---

## 1. Executive Summary & Verdict

This re-review evaluated the delta between Attempt 1 (`38c57405` / `9b4493c3`) and Attempt 2 (`ab83462b`) implementing **User Decision 278** ("no limit on quantities; the user decides how many; a system that blocks it is not OK") and requirements R-190, R-193, R-194, R-195 (amended), R-221, R-233, R-056, R-180, R-235.

The delta was scrutinized against all six findings from Round 1 (F1 [P2] from Claude Opus, F2–F6 [P3] from Claude Opus and Gemini), probing each finding not as an isolated patch but as a bug class across its siblings and edge cases. In particular:
1. **F1 Class (Observation Clamping & Over-Add Authorization):** Verified that `visible_count` schema maximum ($999$) agrees with the parser ($999$); that `validate_placement` names `REPLY_BOUNDS` for any observed count or box list exceeding `MAX_EXISTING_INSTANCES` ($64$) *before* computing `to_add`; that no clamped count can authorize adding missing items; that the ordinal path and `derive_selection` path cleanly enforce named bounds or mismatch refusals across all totals $65$ to $999$ and visible counts $63, 64, 65,$ and $n-1$.
2. **F2 Class (Raw ASCII Ordinal Invariant):** Verified that the raw ASCII check occurs strictly before any NFKC normalization or `casefold()` in `_count_phrase()`, closing Unicode folding leaks (e.g. `ſ` and `ﬁ`).
3. **F3 Class (Duration vs Ordinal Lexical Ambiguity):** Verified that `<tens> second` word ordinals fail closed to `PlacementCode.COUNT_UNESTABLISHED` (routing to human review, not a terminal runtime refusal/crash); verified that cardinal numbers remain completely unaffected; verified that digit forms (`22nd`, `32nd`) continue to function as unambiguous ordinals; and formulated narrower alternative rules for the PM/user decision log.
4. **F4 Class (Ordinal Reply Bound Test Gap):** Verified that ordinals above the reply room ($65$) are covered by parameterized and property-based regression tests asserting `PlacementCode.REPLY_BOUNDS`, killing mutant M9 / R2.
5. **F5 Class (Documentation Synchronization):** Verified that `docs/architecture.md` (lines 70, 73) and `prompts/README.md` (line 27) accurately describe the expanded natural number grammar ($1$–$999$), compound hyphens, duration exclusions, ordinal bounds, and reply limits.
6. **F6 Class (Beyond-Grammar Reason for Ordinals):** Verified that ordinals $\ge 1000$ (`1000th`, `thousandth`, `thousand and first`, etc.) properly evaluate to `PlacementCode.COUNT_BEYOND_GRAMMAR` via `count_beyond_grammar(..., ordinal=True)` when `ordinal_requests` is enabled.
7. **No Regressions:** Verified that all modified lines maintain strict typing, fail-closed semantics, information hygiene (no user text reflection in details/reasons), and contract integrity.

---

## 2. Verdict Table per Round 1 Finding

| Round 1 ID | Orig. Sev. | Scope & Core Issue | Attempt 2 Fix Verification Summary | Re-Review Status |
| :--- | :--- | :--- | :--- | :--- |
| **F1** | **P2** | Schema capped `visible_count` at 64 while totals up to 128 pass grouping; forced decoder could cause over-add authorization. | Schema max raised to 999; parser aligned to 999; `validate_placement` rejects `visible_count > 64` or `existing_boxes > 64` with `REPLY_BOUNDS` before calculating `to_add`. `derive_selection` mirrors bounds. | **VERIFIED FIXED** |
| **F2** | **P3** | Ordinal raw ASCII check ran after `casefold()`, allowing `ſ` (long s) and `ﬁ` ligature to fold to ASCII. | Raw ASCII check `if ordinal and not text.isascii(): return None` moved to the entry of `_count_phrase()` before `casefold()` or NFKC. | **VERIFIED FIXED** |
| **F3** | **P3** | `"a thirty-second timer"` parsed as ordinal 32 due to duration/ordinal ambiguity. | `_numeral_value()` rejects `<tens>` followed by `"second"`. Fails closed to review (`COUNT_UNESTABLISHED`). Cardinals and digit ordinals (`32nd`) unaffected. | **VERIFIED FIXED** (PM Decision Validated) |
| **F4** | **P3** | Test gap: surviving mutant R2 on ordinal `reply_room` ($65$); missing tests for ordinals $> 65$. | Added unit, boundary ($65$), and Hypothesis property tests ($2$–$999$) asserting `REPLY_BOUNDS` on ordinals $> 65$. Mutant killed. | **VERIFIED FIXED** |
| **F5** | **P3** | Documentation drift in `docs/architecture.md` and `prompts/README.md` stating obsolete grammar rules. | Documentation updated in both files to reflect full $1$–$999$ natural words, compound hyphens, duration exclusions, and reply bounds. | **VERIFIED FIXED** |
| **F6** | **P3** | Ordinals $\ge 1000$ (`1000th`, `thousandth`) classified as `COUNT_UNESTABLISHED` instead of `COUNT_BEYOND_GRAMMAR`. | Added `_BEYOND_ORDINAL_WORDS` and `_BEYOND_ORDINAL_DIGITS`; `count_beyond_grammar(..., ordinal=True)` plumbed through `_bind_group()`. | **VERIFIED FIXED** |

---

## 3. Deep-Dive Verification of Fixed Classes and Siblings

### 3.1 Finding F1 (P2): Observation Limits, Proposal Bounds, and Over-Add Prevention

#### Bug Class & Mechanism
In Attempt 1, `visible_count` was bounded in JSON Schema by `MAX_EXISTING_INSTANCES = 64` (`maximum: 64`, `le=64`). Because cardinal totals up to $128$ ($64 + 64$) were accepted at grouping, a scene with $70$ visible cups presented with a requirement of "100 cups" forced a constrained decoder to report `visible_count: 64`. The downstream logic derived `to_add = 100 - 64 = 36`, leading to $70 + 36 = 106$ cups in the scene (an authorized over-addition of $6$ items).

#### Verification of Fix as a Class
1. **Schema & Parser Synchronization:**
   - In [`src/image_correction/observation_audit.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/src/image_correction/observation_audit.py#L3144):
     `properties["visible_count"] = {"type": "integer", "minimum": 0, "maximum": COUNT_GRAMMAR_MAX}` ($999$).
   - In [`_reply_model`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/src/image_correction/observation_audit.py#L3311-L3360):
     `visible_count: Annotated[StrictInt, Field(ge=0, le=COUNT_GRAMMAR_MAX)]` ($999$).
     `existing_boxes: Annotated[list[_WireBox], Field(max_length=COUNT_GRAMMAR_MAX)]` ($999$).
     `new_boxes: Annotated[list[_WireBox], Field(max_length=COUNT_GRAMMAR_MAX)]` ($999$).
   - Both schema and parser permit values up to `COUNT_GRAMMAR_MAX` ($999$), preventing schema-forced truncation or unhandled Pydantic validation errors when observations exceed transport box limits.

2. **Pre-Derivation Guarding in `validate_placement`:**
   In [`validate_placement`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/src/image_correction/observation_audit.py#L3575-L3586):
   ```python
   for name, listed in (
       ("visible_count", reply.visible_count),
       ("existing_boxes", len(reply.existing_boxes)),
   ):
       if listed > MAX_EXISTING_INSTANCES:
           return reject(
               PlacementCode.REPLY_BOUNDS,
               f"{name} {listed}; one reply lists at most {MAX_EXISTING_INSTANCES} existing boxes",
           )
   ```
   This guard executes **prior** to `to_add = group.required_total - reply.visible_count`. If `visible_count > 64` or `len(existing_boxes) > 64`, the plan immediately rejects with `PlacementCode.REPLY_BOUNDS`. `to_add` is never calculated, and no addition is authorized.

3. **Permutation Analysis ($n \in [65, 999]$, visible $\in \{63, 64, 65, n-1\}$):**
   - **Cardinal Totals $129$ to $999$:** Rejected at grouping in `_bind_group()` with `PlacementCode.REPLY_BOUNDS` (`reply_room = 128`).
   - **Cardinal Totals $65$ to $128$:** Grouping succeeds (`reply_room = 128`).
     - *Visible count = 63:* `listed <= 64`. `to_add = n - 63`.
       - For $n \in [65, 127]$: `to_add` $\le 64$. Validates exact addition ($63 + (n - 63) = n$).
       - For $n = 128$: `to_add = 65 > 64`. Caught by `to_add > MAX_ADDED_INSTANCES`, cleanly returning `PlacementCode.REPLY_BOUNDS` (`"65 to add; one reply carries at most 64 new boxes"`).
     - *Visible count = 64:* `listed <= 64`. `to_add = n - 64 \le 64$. Validates exact addition ($64 + (n - 64) = n$).
     - *Visible count = 65:* `listed = 65 > 64`. Triggers `REPLY_BOUNDS` (`"visible_count 65; one reply lists at most 64 existing boxes"`). Zero addition.
     - *Visible count = $n - 1$:*
       - For $n = 65$: $n - 1 = 64$. Validates exact addition of $1$ ($64 + 1 = 65$).
       - For $n \in [66, 128]$: $n - 1 \ge 65 > 64$. Triggers `REPLY_BOUNDS` (`"visible_count {n-1}; one reply lists at most 64 existing boxes"`). Zero addition.

4. **Ordinal Path Integrity:**
   - In `_bind_group()`, `reply_room = MAX_EXISTING_INSTANCES + 1 = 65`.
   - Ordinal totals $66$ to $999$: Rejected at grouping with `PlacementCode.REPLY_BOUNDS` (`"{total} requested; one reply carries at most 65 boxes in total"`).
   - Ordinal total $65$: Grouping passes. Requires `to_add == 1`, meaning `visible_count == 64`.
     - If visible is $64$: Validates exact addition of $1$ ($64 + 1 = 65$).
     - If visible is $63$: `to_add = 2 \ne 1 \implies \text{COUNT_INCONSISTENT}`.
     - If visible is $65$: Caught by `listed > 64 \implies \text{REPLY_BOUNDS}`.

5. **`derive_selection` Path Integrity:**
   In [`src/image_correction/automatic_placement.py:derive_selection`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/src/image_correction/automatic_placement.py#L466-L492):
   - Grouping failures (`REPLY_BOUNDS`, `COUNT_BEYOND_GRAMMAR`) raise `AutomaticPlacementError` immediately with detailed reason codes.
   - For ordinals, `if group.ordinal and reply.visible_count != group.required_total - 1: raise AutomaticPlacementError(REASON_ORDINAL_COUNT_MISMATCH)`.
   - For cardinals, `validate_placement` handles `reply.visible_count > 64` or `len(existing_boxes) > 64`, raising `AutomaticPlacementError(REASON_REPLY_BOUNDS, detail)`.
   - Covered by test [`test_a_visible_count_above_the_reply_bound_is_the_named_bound_refusal`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/tests/unit/test_automatic_add_selection.py#L342) (`listed in (64, 70)`).

**Conclusion:** Zero paths compute a number to add from a clamped or schema-limited count. All sibling paths fail closed with named refusals.

---

### 3.2 Finding F2 (P3): Ordinal Raw ASCII Invariant

#### Bug Class & Mechanism
In Attempt 1, `_count_phrase()` performed `raw_text = text.casefold().strip()` before checking whether the raw tokens were ASCII. Certain non-ASCII characters possess ASCII equivalents under Unicode casefolding without NFKC (e.g., Latin small letter sharp s `ſ` (U+017F) casefolds to `"s"`; Latin small ligature `ﬁ` (U+FB01) casefolds to `"fi"`). As a result, `"a ſecond mug"` and `"a ﬁfth mug"` passed the check and returned established counts of $2$ and $5$.

#### Verification of Fix
In [`src/image_correction/observation_audit.py:2210`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/src/image_correction/observation_audit.py#L2210):
```python
if ordinal and not text.isascii():
    return None
```
This check is positioned at the very top of `_count_phrase()`, prior to `text.casefold().strip()` and `unicodedata.normalize("NFKC", text)`.

**Sibling Coverage:**
Cardinals retain their explicit compatibility-numeric policy at lines 2229–2234 (single compatibility numeric character admitted; multi-character non-decimals like `"2²"` rejected). Ordinals strictly require pure raw ASCII. Tested in [`test_an_ordinal_is_plain_ascii_in_its_raw_spelling`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/tests/unit/test_quantity_caps_grammar.py#L420-L435) covering fullwidth characters, `\u017fecond`, `\ufb01fth`, `twenty-\ufb01fth`, and `\u017feventh`. Clean.

---

### 3.3 Finding F3 (P3): Duration vs Ordinal Ambiguity ("thirty-second timer")

#### Bug Class & Mechanism
In English, phrases of the form `<tens>-second` (e.g. `thirty-second`, `twenty second`, `ninety-second`) frequently function as compound duration adjectives modifying temporal or instrument nouns (e.g. "a thirty-second timer", "a twenty-second clip"). In Attempt 1, these were parsed as ordinals ($32, 22$), causing the system to attempt adding the 32nd timer if 31 were present.

#### Verification of Fix
In [`src/image_correction/observation_audit.py:2180`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/src/image_correction/observation_audit.py#L2180):
```python
if words[-1] == "second" and len(words) > 1 and words[-2] in _TENS_VALUES:
    return None
```
1. **Fails Closed to Review:**
   When `_numeral_value()` returns `None`, `_count_phrase()` returns `None`. In `_bind_group()`, this yields `PlacementCode.COUNT_UNESTABLISHED`. In the pipeline and runtime, `COUNT_UNESTABLISHED` translates to `automatic_add_count_unestablished`, which routes the request to human review (`NEEDS_REVIEW` / `review_required`). It is **not** an unhandled exception or fatal termination.
2. **Cardinal Safety:**
   The check is located exclusively within the `if ordinal:` branch of `_numeral_value()`. Cardinals are returned earlier via `if not ordinal: return _cardinal_words(words)`. Thus, `"thirty-two mugs"` or `"twenty mugs"` are never affected.
3. **Digit Form Ordinals Preserved:**
   Digit forms such as `"32nd timer"`, `"22nd clip"` match `_DIGIT_ORDINAL` and return the integer value directly, bypassing word-based duration ambiguity.
4. **Oracle Alignment:**
   [`tests/unit/number_forms.py:duration_ambiguous`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/tests/unit/number_forms.py#L303) defines `n % 100 in range(22, 93, 10)`, restricting accepted word spellings for $22, 32, \dots, 92$ to digit-only forms in `ordinal_forms()`.
5. **Alternative / Narrower Rule Suggestion (for PM / User Review):**
   *Current Rule:* Broad lexical exclusion of all `<tens> second` word ordinals regardless of the trailing noun.
   *Proposed Narrower Rule:* If the PM desires to re-enable word ordinals like `"twenty-second mug"`, a noun-head categorization filter could be applied: only classify `<tens> second` as ambiguous if the head noun matches an allowlist of time/temporal/media nouns (e.g. `timer`, `clock`, `clip`, `video`, `pause`, `delay`, `interval`, `exposure`, `countdown`, `recording`), while allowing unambiguous physical nouns (`mug`, `cup`, `plate`, `chair`).
   *Assessment:* In the absence of an officially certified lexical taxonomy, the current fail-closed behavior to human review is the most conservative and secure choice.

---

### 3.4 Finding F4 (P3): Ordinal Tests Above Reply Ceiling & Mutant R2 / M9

#### Bug Class & Mechanism
In Attempt 1, `_bind_group()` defined `reply_room = MAX_EXISTING_INSTANCES + (1 if ordinal_bound else MAX_ADDED_INSTANCES)`. If mutant R2 altered `+ 1` to `+ MAX_ADDED_INSTANCES` for ordinals, an ordinal of $66 \dots 128$ would bypass grouping and fail at a later stage. The test suite lacked an explicit assertion that an ordinal $> 65$ produces `PlacementCode.REPLY_BOUNDS`.

#### Verification of Fix
In [`tests/unit/test_quantity_caps_grammar.py:614-662`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/tests/unit/test_quantity_caps_grammar.py#L614-L662):
- [`test_an_ordinal_above_the_reply_room_names_the_bound`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/tests/unit/test_quantity_caps_grammar.py#L633): Explicitly asserts `PlacementCode.REPLY_BOUNDS` and detail `"{requested} requested; one reply carries at most 65 boxes in total"` for `"sixty-sixth"`, `"66th"`, `"hundred and first"`, and `"999th"`.
- [`test_the_largest_ordinal_a_reply_can_carry_is_planned`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/tests/unit/test_quantity_caps_grammar.py#L642): Asserts `"sixty-fifth"` ($65$) is planned with `required_total == 65`.
- [`test_an_ordinal_is_planned_or_refused_by_the_named_reply_bound`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/tests/unit/test_quantity_caps_grammar.py#L649): Hypothesis property over all $n \in [2, 999]$, asserting plan creation for $n \le 65$ and `REPLY_BOUNDS` for $n > 65$.

Mutant R2 / M9 is killed. Test coverage gap closed.

---

### 3.5 Finding F5 (P3): Documentation Synchronization

#### Bug Class & Mechanism
`docs/architecture.md` and `prompts/README.md` contained legacy text describing the old limits ("one through twelve", ASCII alphabet with no hyphens).

#### Verification of Fix
1. [`docs/architecture.md:70`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/docs/architecture.md#L70):
   Updated to state: `"exactly one numeral (ASCII digits or number words, 1 to 999, one contiguous numeral; ordinals from 2 only when the planner enables them)"`. Further documents the `<tens>-second` duration exclusion, the `1000th`/`thousandth` beyond-grammar rule, and the $64$ box transport limits.
2. [`docs/architecture.md:73`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/docs/architecture.md#L73) & [`prompts/README.md:27`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/prompts/README.md#L27):
   Explicitly includes the ASCII hyphen inside closed compound numerals (`twenty-one`, `sixty-fifth`) in the closed alphabet definition.

Documentation is fully aligned with implementation.

---

### 3.6 Finding F6 (P3): Beyond-Grammar Reason for Ordinals $\ge 1000$

#### Bug Class & Mechanism
In Attempt 1, `count_beyond_grammar()` checked only cardinal tokens (`_BEYOND_WORDS` and `_BEYOND_DIGITS`) and substituted `"five"`, calling `trusted_count(substitute, target, ordinal=False)`. Consequently, `"add the 1000th mug"` or `"add a thousandth mug"` returned `False` and were classified as `PlacementCode.COUNT_UNESTABLISHED` instead of `PlacementCode.COUNT_BEYOND_GRAMMAR`.

#### Verification of Fix
1. **Ordinal Vocabulary Expansion:**
   - [`_BEYOND_ORDINAL_WORDS`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/src/image_correction/observation_audit.py#L941): `frozenset(f"{word}th" for word in _BEYOND_WORDS)` (`thousandth`, `millionth`, etc.).
   - [`_BEYOND_ORDINAL_DIGITS`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/src/image_correction/observation_audit.py#L1090): `re.compile(r"[1-9][0-9]{3,}(?:st|nd|rd|th)")`.
   - Included in `_numeral_token()` at lines 2102 and 2105.
2. **`count_beyond_grammar` Signature & Logic:**
   In [`src/image_correction/observation_audit.py:2261-2296`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/src/image_correction/observation_audit.py#L2261-L2296):
   - Accepts keyword-only parameter `*, ordinal: bool = False`.
   - Recognizes `_BEYOND_ORDINAL_WORDS` and `_BEYOND_ORDINAL_DIGITS` when `ordinal=True`.
   - Generates substitution using `"fifth"` if `ordinal` else `"five"`.
   - Calls `trusted_count(substitute, target, entity_names=entity_names, ordinal=ordinal)`.
3. **Plumbing in `_bind_group`:**
   In [`src/image_correction/observation_audit.py:2865-2868`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/src/image_correction/observation_audit.py#L2865-L2868):
   ```python
   if count_beyond_grammar(item.text, target, entity_names) or (
       ordinal_requests
       and count_beyond_grammar(item.text, target, entity_names, ordinal=True)
   ):
       return _Refusal(PlacementCode.COUNT_BEYOND_GRAMMAR, ...)
   ```
   If `ordinal_requests` is enabled in configuration, out-of-bounds ordinals cleanly return `PlacementCode.COUNT_BEYOND_GRAMMAR`.
4. **Verification via Tests:**
   [`test_an_ordinal_beyond_the_grammar_is_named_and_never_counted`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/tests/unit/test_quantity_caps_grammar.py#L402), [`test_an_ordinal_over_the_grammar_gets_the_beyond_grammar_reason`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/tests/unit/test_quantity_caps_grammar.py#L666), and [`test_a_compound_ordinal_over_the_grammar_gets_the_beyond_grammar_reason`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/qcaps-rereview/tests/unit/test_quantity_caps_grammar.py#L674) verify `1000th`, `thousandth`, `thousand and first`, and `99999th`.

---

## 4. Regression Analysis on Changed Lines

Every file touched in delta `9b4493c3..ab83462b` was audited for regressions:

1. **`src/image_correction/observation_audit.py`:**
   - *Line 855–859 (Comments):* Clarifies protocol bounds; no runtime side effects.
   - *Line 941, 1090 (Beyond ordinal tokens):* Pure constants and regex patterns.
   - *Line 2102, 2105 (`_numeral_token`):* Extends recognition to beyond ordinal tokens without impacting standard numeral boundaries.
   - *Line 2180 (`_numeral_value`):* Safe guard on `<tens> second`; correctly scoped to `ordinal=True`.
   - *Line 2210 (`_count_phrase`):* Safe early exit on non-ASCII ordinals.
   - *Line 2229 (`_count_phrase`):* Guards compatibility-numeric check to cardinals only (`if not ordinal:`).
   - *Line 2261–2296 (`count_beyond_grammar`):* Default `ordinal=False` preserves exact caller behavior for all existing cardinal invocations.
   - *Line 2865–2868 (`_bind_group`):* Safe fallback branching; correctly gates ordinal beyond-grammar check behind `ordinal_requests`.
   - *Line 3144 (`placement_schema`):* Replaces hardcoded 64 with `COUNT_GRAMMAR_MAX` ($999$); matches parser.
   - *Line 3311, 3357 (`_reply_model`):* Replaces hardcoded 64 with `COUNT_GRAMMAR_MAX` ($999$); parser accepts valid VLM observations.
   - *Line 3578–3605 (`validate_placement`):* Clean iteration over `("visible_count", "existing_boxes")`; guards `new_boxes` length; emits strictly formatted refusal details without user string interpolation.
2. **`tests/unit/number_forms.py`:**
   - Synchronizes test oracle `duration_ambiguous()` with implementation.
3. **`tests/unit/test_automatic_add_selection.py` & `test_quantity_caps_grammar.py`:**
   - Strict assertions, comprehensive edge-case parametrization, and Hypothesis property tests.

No regressions detected.

---

## 5. Configuration Audit and Retained Literals

Per AGENTS.md Section 5, literals retained or modified in the changed path were verified:

| File / Component | Literal / Identifier | Classification | Rationale |
| :--- | :--- | :--- | :--- |
| `src/image_correction/observation_audit.py` | `COUNT_GRAMMAR_MAX = 999` | `protocol-bound` | Bound of closed cardinal/ordinal natural number grammar. |
| `src/image_correction/observation_audit.py` | `MAX_REPLY_BOXES = 64` | `protocol-bound` | Maximum bounding box transport ceiling for a single VLM response. |
| `src/image_correction/observation_audit.py` | `MAX_EXISTING_INSTANCES = 64` | `protocol-bound` | Bound on pre-existing instance boxes listed in response. |
| `src/image_correction/observation_audit.py` | `MAX_ADDED_INSTANCES = 64` | `protocol-bound` | Bound on new instance boxes listed in response. |
| `src/image_correction/observation_audit.py` | `_BEYOND_ORDINAL_WORDS`, `_BEYOND_ORDINAL_DIGITS` | `protocol-bound` | Closed vocabulary for detecting numerals $> 999$. |
| `src/image_correction/observation_audit.py` | `<tens> second` exclusion | `protocol-bound` | Disambiguation invariant for temporal units vs ordinals. |
| `tests/unit/test_quantity_caps_grammar.py` | Test counts ($64, 65, 70, 100, 999$) | `test-only` | Boundary test fixtures. |

No `defect`, `configurable`, or unclassified literals remain.

---

## 6. Final Recommendation

**ACCEPT**

All six Round 1 findings (F1 through F6) have been thoroughly resolved as bug classes. The implementation in delta `9b4493c3..ab83462b` is rigorous, fully type-safe, adheres to User Decision 278, and provides airtight fail-closed enforcement against improper autonomous edit authorizations.
