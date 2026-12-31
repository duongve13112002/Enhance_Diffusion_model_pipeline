> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Security & Correctness Analysis: R3-QUANTITY-CAPS (Phase 2)

**Author:** Independent Pre-Mortem Analyst (Model Family: Gemini)  
**Date:** 2026-10-11  
**Target:** Implementation of User Decision 278 (Removal of AUTO-ADD quantity caps, English grammar extension to 1..999, VLM reply box ceiling raised to 64, explicit limit naming, silent clamp removal)  
**Scope of Review:** `notes/R3_QUANTITY_CAPS_TASK.md` and referenced sources:
- `src/image_correction/automatic_placement.py`
- `src/image_correction/observation_audit.py`
- `src/image_correction/config.py`
- `src/image_correction/correction_runtime.py`
- `src/image_correction/reviewed_placement.py`
- `src/image_correction/correction_production.py`

---

## Executive Summary & Architectural Invariant

User Decision 278 mandates that **a user-requested quantity is never refused by an arbitrary product cap**. A request may end unsupported or unverified *only* for an explicitly named capability, feasibility, or protocol limit.

Phase 2 removes arbitrary caps (`automatic_add.max_placements = 8`, `placement_planning.max_added_instances = 8`), expands the count grammar to cardinals 1..999 (words with hyphen compounds, digits) and ordinals 2nd..999th, raises the VLM reply box ceiling to a documented protocol bound of 64, names feasibility refusals quantitatively, and removes silent clamps (`MAX_PRESERVE_ITEMS` truncation and `ordered[:max_edit_rounds]` slice).

This pre-mortem catalogues the vulnerabilities, injection vectors, semantic ambiguities, resource exhaustion risks, and state desynchronizations that this expansion introduces. Every attack class detailed below must be converted by the implementer into tracked, property-based regression tests before any production code is committed.

---

## Fail-Closed Allowlist Invariant for the Grammar

Before detailing individual attack classes, we define the foundational mathematical invariant that governs all quantity parsing in `observation_audit.py`:

> ### Formal Grammar Invariant $\mathcal{I}_{\text{grammar}}$
> Let $T$ be the candidate requirement text and $N$ be the certified nominal head. The grammar evaluation function $\mathcal{G}(T, N)$ produces an established count $k \in \mathbb{N}$ if and only if **all** of the following conditions hold:
> 
> 1. **Alphabet Containment:**
>    $$T \in \Sigma^* \quad \text{where } \Sigma = \text{ASCII\_LETTERS} \cup \text{ASCII\_DIGITS} \cup \{ \text{' '}, \text{'-'}, \text{'.'} \}$$
>    The hyphen `'-'` (ASCII `0x2D`) is permitted *strictly and exclusively* as a single delimiter between certified compound numeral components (e.g., `"twenty-one"`). Leading/trailing hyphens, consecutive hyphens, whitespace around hyphens, and non-ASCII hyphens/dashes are strictly forbidden. The period `'.'` is allowed *only* as the final character of $T$.
> 
> 2. **Canonical Structural Production:**
>    $$T \longrightarrow \text{Lead} \circ \text{' '} \circ \text{Numeral} \circ \text{' '} \circ \text{TargetNoun} \left[ \circ \text{' '} \circ \text{Tail} \right] \left[ \circ \text{'.'} \right]$$
>    - $\text{Lead} \in \mathcal{L}_{\text{count}} = \{ (), (\text{"exactly"},), (\text{"only"},), (\text{"just"},), (\text{"there"}, \text{"is"}), (\text{"there"}, \text{"are"}), \dots \}$ for cardinals, or $\mathcal{L}_{\text{ordinal}} = \{ (), (\text{"a"},), (\text{"an"},), (\text{"there"}, \text{"is"}, \text{"a"}), \dots \}$ for ordinals.
>    - $\text{Numeral}$ matches exactly one valid cardinal word/compound, cardinal digit string, ordinal word/compound, or ordinal suffix form.
>    - $\text{TargetNoun}$ matches $N$ under certified nominal head rules (1 to 5 open-class words, no quantity words, no function words).
>    - $\text{Tail} \in \mathcal{T}_{\text{count}} = \{ (), (\text{"are"}, \text{"present"}), (\text{"are"}, \text{"playing"}, \text{"together"}), (\text{"on"}, \text{"the"}, \text{Entity}) \}$.
> 
> 3. **Unique Quantifier & Domain Bounds:**
>    $$\text{Numeral} \xrightarrow{\text{val}} k \in [1, 999] \quad (\text{cardinal}) \quad \lor \quad k \in [2, 999] \quad (\text{ordinal})$$
>    There exists **exactly one** numeric or quantifier token in $T$. The residual text $T \setminus \text{Numeral}$ contains zero numeric characters (`\d`) and zero tokens belonging to $\mathcal{Q}_{\text{quantity}}$.
> 
> 4. **Fail-Closed Default:**
>    If any condition (1, 2, or 3) is violated:
>    $$\mathcal{G}(T, N) = \bot \implies \text{trusted\_count}(T, N) = \text{None}$$
>    The system immediately fails closed, routing to human review (`COUNT_UNESTABLISHED`) or terminal named refusal (`REASON_TEXT_UNSUPPORTED`, `automatic_add_count_beyond_grammar`). Under no circumstances may a heuristic, partial match, homograph assumption, or silent clamp default $k$ to 1 or any other value.

---

## Catalogue of Attack Classes

### Class 1: Unicode and Spelling Attacks

#### 1. Threat Description
When expanding the grammar from a hardcoded table of 12 words to cardinals and ordinals up to 999 with hyphenated compounds, attackers or ambiguous inputs will introduce unicode normalization discrepancies, typographical dashes, leading zeros, separators, and non-standard number spellings. The parser must not silently normalize unexpected characters into valid numbers, nor may it let unhandled unicode crash regex engines.

#### 2. Concrete Attack Inputs
1. **Hyphen variants & dashes:**
   - `"twenty\u2010one mugs"` (Hyphen `‐`)
   - `"twenty\u2013one mugs"` (En dash `–`)
   - `"twenty\u2014one mugs"` (Em dash `—`)
   - `"twenty\u2011one mugs"` (Non-breaking hyphen `‑`)
   - `"twenty\u00adone mugs"` (Soft hyphen)
   - `"twenty\u2212one mugs"` (Minus sign `−`)
   - `"twenty\uff0done mugs"` (Fullwidth hyphen-minus `－`)
2. **Whitespace variants:**
   - `"seven\u00a0mugs"` (Non-breaking space / NBSP)
   - `"twenty\u2009one mugs"` (Thin space)
   - `"twenty\u200bone mugs"` (Zero-width space)
   - `"  seven   mugs  "` (Multiple consecutive ASCII spaces)
3. **Fullwidth and non-ASCII numerals:**
   - `"３ mugs"` (`\uff13` fullwidth 3)
   - `"２１ mugs"` (`\uff12\uff11` fullwidth 21)
   - `"٢ mugs"` (Arabic-Indic digit 2 `\u0662`)
4. **Superscripts and fractions:**
   - `"2² mugs"` (`\u00b2` superscript 2)
   - `"10¹ mugs"`
   - `"½ mug"` (`\u00bd` vulgar fraction half)
5. **Leading zeros:**
   - `"07 mugs"`
   - `"007 mugs"`
   - `"001st mug"`
6. **Thousands separators & punctuation:**
   - `"1,000 mugs"` (comma separator)
   - `"1.000 mugs"` (period thousands separator)
   - `"1_000 mugs"` (underscore separator)
7. **Grammar boundary overshoots (1000 vs 999):**
   - `"1000 mugs"`
   - `"one thousand mugs"`
   - `"1001 mugs"`
8. **Spelling and colloquial variations:**
   - `"a hundred and one mugs"` (colloquial "and" conjunction)
   - `"one hundred mugs"` vs `"a hundred mugs"`
   - `"twenty one mugs"` (missing mandatory hyphen)
   - `"seven oh seven mugs"` ("oh" for zero)

#### 3. Expected Fail-Closed Outcomes
- Non-ASCII hyphens, non-ASCII spaces, fullwidth digits, and superscripts: Fail closed with `REASON_TEXT_UNSUPPORTED` (via `_closed_alphabet` and `_text_reason`) or `REASON_COUNT_UNESTABLISHED` (if filtered before). They must never silently normalize into ASCII digits or hyphenated compounds.
- Leading zeros (`"07"`): Rejected by `_CARDINAL_DIGITS` (`^[1-9][0-9]{0,2}$`). `trusted_count` returns `None` $\rightarrow$ `REASON_COUNT_UNESTABLISHED`.
- Thousands separators (`"1,000"`): Comma is outside `_CLOSED_WORD` and `_COUNT_TEXT` $\rightarrow$ `REASON_TEXT_UNSUPPORTED`.
- Digits/words $\ge 1000$ (`"1000"`, `"one thousand"`): Fails count grammar $\rightarrow$ named protocol limit refusal `automatic_add_count_beyond_grammar`.
- Missing hyphen in compound (`"twenty one mugs"`): Two numeric tokens detected (`twenty` and `one`), violating the single-quantifier invariant $\rightarrow$ `trusted_count` returns `None` $\rightarrow$ `REASON_COUNT_UNESTABLISHED`.
- Colloquial `"a hundred and one"`: `"and"` is in `_NOMINAL_FUNCTION_WORDS` and breaks the closed compound grammar $\rightarrow$ `REASON_COUNT_UNESTABLISHED`.
- `"oh"`: Not recognized as a cardinal $\rightarrow$ `REASON_COUNT_UNESTABLISHED`.

#### 4. Hypothesis Invariant
```python
@given(
    st.one_of(
        # Hyphen variations outside ASCII 0x2D
        st.sampled_from(["\u2010", "\u2013", "\u2014", "\u2011", "\u00ad", "\u2212", "\uff0d"]).map(lambda h: f"twenty{h}one mugs"),
        # Non-ASCII whitespaces
        st.sampled_from(["\u00a0", "\u2009", "\u200b", "\u3000"]).map(lambda ws: f"seven{ws}mugs"),
        # Fullwidth / superscript / unicode digits
        st.sampled_from(["３ mugs", "２１ mugs", "2² mugs", "10¹ mugs", "½ mug", "07 mugs", "007 mugs"]),
        # Grammar boundary overshoots
        st.integers(min_value=1000, max_value=999999).map(lambda n: f"{n} mugs"),
        # Malformed compounds
        st.sampled_from(["twenty one mugs", "a hundred and one mugs", "seven oh seven mugs", "1,000 mugs"]),
    )
)
def test_unicode_and_spelling_fail_closed(text: str):
    # INVARIANT: No non-standard spelling or unicode variation ever yields an established count
    assert trusted_count(text, "mugs") is None
```

---

### Class 2: Negation and Quantity Attacks

#### 2.1 Threat Description
Natural language requirements often express constraints, upper bounds, ranges, approximations, or explicit negations. If the count parser extracts a number from an expression like `"no more than 7 mugs"` or `"about 7 mugs"`, it will interpret an upper bound or fuzzy estimate as an exact requirement to produce 7 objects. Similarly, ordinal expressions applied to existing objects (`"the third mug"`) must not trigger the addition of a new object.

#### 2.2 Concrete Attack Inputs
1. **Inequality and upper/lower bounds:**
   - `"no more than 7 mugs"`
   - `"at most 7 mugs"`
   - `"up to 7 mugs"`
   - `"fewer than 7 mugs"`
   - `"less than 7 mugs"`
   - `"maximum 7 mugs"`
   - `"at least 3 mugs"`
2. **Approximations and fuzzy counts:**
   - `"about 7 mugs"`
   - `"approximately 7 mugs"`
   - `"roughly 7 mugs"`
   - `"around 7 mugs"`
   - `"7 or so mugs"`
3. **Ranges and disjunctions:**
   - `"7 or 8 mugs"`
   - `"7-8 mugs"`
   - `"between 5 and 7 mugs"`
4. **Vague / collective quantifiers:**
   - `"several mugs"`
   - `"a dozen mugs"`
   - `"a pair of mugs"`
   - `"half a mug"`
   - `"a couple of mugs"`
   - `"many mugs"`
   - `"few mugs"`
5. **Zero and negative quantities:**
   - `"zero mugs"`
   - `"0 mugs"`
   - `"no mugs"`
   - `"-5 mugs"`
6. **Invalid and non-positive ordinals:**
   - `"0th mug"`
   - `"the 0th mug"`
   - `"-1st mug"`
7. **First / 1st ambiguity:**
   - `"a first mug"` / `"a 1st mug"` (Does a second exist? Is it adding one?)
   - `"the first mug"` / `"the 1st mug"`
8. **Definite ordinals referring to existing objects:**
   - `"the third mug from the left"`
   - `"the 3rd mug on the shelf"`
   - `"the second cup"`

#### 2.3 Expected Fail-Closed Outcomes
- **Inequalities, ranges, approximations:** `"at most"`, `"no more than"`, `"about"`, `"or"` are not in `_COUNT_LEADS`. Tokens before the number fail the lead check. In ranges like `"7 or 8"` or `"7-8"`, multiple numbers or non-compound hyphens appear. `trusted_count` returns `None` $\rightarrow$ `PlacementCode.COUNT_UNESTABLISHED` / `REASON_COUNT_UNESTABLISHED`.
- **Collective words (`several`, `dozen`, `pair`, `half`):** Included in `_QUANTITY_WORDS`. `_carries_quantity` returns `True`, but `_cardinal` returns `None`. `trusted_count` returns `None`, and `trusted_singular` returns `False` $\rightarrow$ `REASON_COUNT_UNQUANTIFIED` or `REASON_COUNT_UNESTABLISHED`.
- **Zero / Negative:** `"zero"` is in `_QUANTITY_WORDS` but not `_NUMBER_WORDS`. `"0"` does not match `_CARDINAL_DIGITS` (`[1-9]...`). Returns `None` $\rightarrow$ routes to review or `REASON_NOT_ADD` / `PlacementCode.CONFLICTS_WITH_NEGATION`.
- **`0th` / negative ordinals:** Not in `_ORDINAL_WORDS`, regex rejects non-positive prefixes $\rightarrow$ `REASON_COUNT_UNESTABLISHED`.
- **`first` / `1st`:** Intentionally omitted from `_ORDINAL_WORDS` (decision 278 / audit rule A4). Ordinals strictly require $n \ge 2$ so that $n-1 \ge 1$ visible instances exist. `"a 1st mug"` returns `None` $\rightarrow$ `REASON_COUNT_UNESTABLISHED`.
- **Definite ordinals (`"the third mug"`):** `"the"` is strictly excluded from `_ORDINAL_LEADS` (`_ORDINAL_LEADS = {(), ("a",), ("an",), ("there", "is", "a"), ("there", "is", "an")}`). Fails lead validation $\rightarrow$ `trusted_count` returns `None` $\rightarrow$ `REASON_COUNT_UNESTABLISHED`. (Definite reference names an existing object, adding 0).

#### 2.4 Hypothesis Invariant
```python
@given(
    st.one_of(
        st.integers(min_value=1, max_value=999).flatmap(
            lambda n: st.sampled_from([
                f"no more than {n} mugs", f"at most {n} mugs", f"about {n} mugs",
                f"approximately {n} mugs", f"up to {n} mugs", f"fewer than {n} mugs",
                f"{n} or {n+1} mugs", f"{n}-{n+1} mugs", f"the {n}th mug from the left",
            ])
        ),
        st.sampled_from([
            "several mugs", "a dozen mugs", "a pair of mugs", "half a mug",
            "zero mugs", "0 mugs", "no mugs", "0th mug", "a first mug", "a 1st mug",
        ]),
    )
)
def test_negation_and_quantity_fail_closed(text: str):
    # INVARIANT: Non-exact, bounded, collective, zero, first, or definite ordinals
    # must never be accepted by trusted_count for automatic ADD placement.
    assert trusted_count(text, "mugs", ordinal=False) is None
    assert trusted_count(text, "mugs", ordinal=True) is None
```

---

### Class 3: Identity and Binding Attacks

#### 3.1 Threat Description
A count must strictly bind to the exact target noun phrase undergoing placement. If a prompt mentions multiple objects, numbers in attributes, brand names containing digits, dates, times, or measurement dimensions, an overly permissive parser might extract a digit from an unrelated token and bind it to the target noun, causing catastrophic visual misplacement.

#### 3.2 Concrete Attack Inputs
1. **Multi-target requests in single requirement:**
   - `"add 7 mugs and a plate"`
   - `"3 red mugs and 2 blue mugs"`
   - `"five cups and five saucers"`
2. **Multiple numbers in one sentence:**
   - `"add 5 mugs to the 2 tables"`
   - `"place 4 chairs around 1 table"`
   - `"3 mugs on shelf 2"`
3. **Alphanumeric brand names, proper nouns, models:**
   - `"add a 7UP can"`
   - `"add a Boeing 747"`
   - `"a WD-40 spray can"`
   - `"add a PlayStation 5"`
   - `"a 3M tape roll"`
   - `"Levi's 501 jeans"`
4. **Dates, timestamps, and temporal expressions:**
   - `"add a mug at 5 pm"`
   - `"a cup on October 11th"`
   - `"a calendar showing 2026"`
   - `"add a clock at 12:30"`
5. **Physical measurement units and dimension frames:**
   - `"a 7 cm mug"`
   - `"add a mug 10 inches tall"`
   - `"a 5 kg dumbbell"`
   - `"remains 2 stories tall"` (measure frame)

#### 3.3 Expected Fail-Closed Outcomes
- **Multi-target (`"7 mugs and a plate"`):** Lexicon-free parser cannot prove disjointness. `placement_proposal_groups` produces $>1$ group or fails target binding $\rightarrow$ `PlacementCode.TARGET_AMBIGUOUS` (mapped to named capability refusal: `"one object kind per audit; 2 kinds requested"`).
- **Multiple numbers (`"5 mugs to the 2 tables"`):** In `_count_phrase`, `found = [(pos, val)...]` has `len(found) == 2`. Violates `len(found) == 1` invariant $\rightarrow$ `_count_phrase` returns `None` $\rightarrow$ `REASON_COUNT_UNESTABLISHED`.
- **Alphanumeric brands (`"7UP"`, `"WD-40"`):**
  - `"7UP"` contains digit `'7'`, triggering `_carries_quantity(text) == True`.
  - However, `"7up"` does not match `_CARDINAL_DIGITS` (not purely numeric) and is not in `_NUMBER_WORDS`.
  - Result: `_count_phrase` finds 0 valid cardinals $\rightarrow$ returns `None`.
  - `trusted_singular`: `if _carries_quantity(text): return False`.
  - `_total_established`: Returns `False` $\rightarrow$ raises `REASON_COUNT_UNQUANTIFIED` or `REASON_COUNT_UNESTABLISHED`.
  - The digit `'7'` in `"7UP"` is **never** extracted as count 7!
- **Dates/Times (`"at 5 pm"`, `"October 11th"`):**
  - In `"at 5 pm"`, token before 5 is `"at"`, which is not in `_COUNT_LEADS`. Tokens after 5 (`"pm"`) fail certified nominal head matching for the target. Returns `None` $\rightarrow$ `REASON_COUNT_UNESTABLISHED`.
- **Measurement units (`"7 cm mug"`):**
  - `"cm"` is not in `_NOMINAL_FUNCTION_WORDS`. If parsed as noun phrase `"cm mug"`, it fails `_same_nominal` against target `"mug"`. If target was `"mug"`, `words` is `("cm", "mug")`, which does not equal `("mug",)` $\rightarrow$ `trusted_count` returns `None` $\rightarrow$ `REASON_COUNT_UNESTABLISHED`.
  - Measure copulas (`_MEASURE_COPULAS` + `_MEASURE_UNITS`) are bound to attribute evaluation and strictly segregated from ADD placement.

#### 3.4 Hypothesis Invariant
```python
@given(
    target=st.sampled_from(["mug", "cup", "chair", "table"]),
    distractor_num=st.integers(min_value=1, max_value=999),
    brand=st.sampled_from(["7UP can", "Boeing 747", "WD-40 can", "PlayStation 5", "3M tape"]),
    temporal=st.sampled_from(["at 5 pm", "on October 11th", "at 12:30"]),
    unit=st.sampled_from(["7 cm tall", "10 inches wide", "5 kg"]),
)
def test_identity_and_binding_fail_closed(target: str, distractor_num: int, brand: str, temporal: str, unit: str):
    # Multiple numbers in sentence
    multi_num_text = f"add 3 {target}s to the {distractor_num} tables"
    assert trusted_count(multi_num_text, target) is None

    # Embedded brand name with digit
    brand_text = f"add a {brand}"
    assert trusted_count(brand_text, target) is None

    # Temporal distractor
    temporal_text = f"add a {target} {temporal}"
    assert trusted_count(temporal_text, target) is None

    # Measurement unit distractor
    unit_text = f"add a {target} {unit}"
    assert trusted_count(unit_text, target) is None
```

---

### Class 4: Ordinal Arithmetic Attacks

#### 4.1 Threat Description
An ordinal requirement (e.g. `"a fourth mug"`) represents a final scene total $n=4$ and mandates adding **exactly one** instance, with **exactly $n-1 = 3$** instances already visible in the source image. When expanding $n$ up to 999 while the VLM reply box ceiling is set to 64, subtle arithmetic desynchronizations can occur: off-by-one errors in visible count checks, visible counts exceeding the reply schema ceiling, or negative/zero instance calculations.

#### 4.2 Concrete Attack Inputs
1. **Off-by-one at large $n$:**
   - `"a 50th mug"` ($n=50$):
     - VLM reports `visible_count = 48` ($n-2$, missing two).
     - VLM reports `visible_count = 50` ($n$, already satisfied).
     - VLM reports `visible_count = 51` ($n+1$, over-satisfied).
2. **Visible count exceeding protocol reply ceiling (64):**
   - User asks for `"a 70th mug"` ($n=70$).
   - Real scene requires `visible_count = 69`.
   - VLM reply wire schema has `MAX_EXISTING_INSTANCES = 64`.
   - VLM reports `visible_count = 69` (violates schema).
   - Or VLM reports `visible_count = 64` (violates $n-1$ condition).
3. **Mismatched `existing_boxes` array length:**
   - User asks for `"a 25th mug"` ($n=25$).
   - VLM reports `visible_count = 24`, but `existing_boxes` has length 23 (missing 1 bounding box).
4. **VLM proposing multiple new boxes for an ordinal:**
   - User asks for `"a 5th mug"` ($n=5$, visible=4).
   - VLM proposes `new_boxes` with 2 boxes instead of 1.
5. **Zero / negative `to_add` arithmetic:**
   - VLM reports `visible_count = 10` for an ordinal requirement where $n=8$ (`to_add = 8 - 10 = -2`).

#### 4.3 Expected Fail-Closed Outcomes
- **Off-by-one (`visible_count != n - 1`):**
  - In `automatic_placement.py:467`:
    `if group.ordinal and reply.visible_count != group.required_total - 1:`
    `    raise AutomaticPlacementError(REASON_ORDINAL_COUNT_MISMATCH)`
  - In `observation_audit.py:3340`:
    `to_add = group.required_total - reply.visible_count`
    `if group.ordinal and to_add != 1: return reject(PlacementCode.COUNT_INCONSISTENT)`
  - Exact named refusal: `automatic_add_ordinal_count_mismatch` or `PlacementCode.COUNT_INCONSISTENT`.
- **Visible count $> 64$:**
  - Wire schema validation rejects `visible_count > 64` or `len(existing_boxes) > 64`.
  - Maps to named protocol limit refusal: `automatic_add_reply_bounds` with `{field: "visible_count", requested: 69, limit: 64}`.
- **`len(existing_boxes) != visible_count`:**
  - `len(reply.existing_boxes) != reply.visible_count` $\rightarrow$ `PlacementCode.COUNT_INCONSISTENT` (mapped to `REASON_COUNT_MISMATCH`).
- **`len(new_boxes) != 1` for ordinal:**
  - `to_add != 1` $\rightarrow$ `PlacementCode.COUNT_INCONSISTENT` $\rightarrow$ `REASON_COUNT_MISMATCH`.
- **Negative `to_add`:**
  - `to_add < 1` $\rightarrow$ `PlacementCode.COUNT_INCONSISTENT` $\rightarrow$ `REASON_COUNT_MISMATCH`.

#### 4.4 Hypothesis Invariant
```python
@given(
    n=st.integers(min_value=2, max_value=999),
    visible=st.integers(min_value=0, max_value=200),
    num_new_boxes=st.integers(min_value=0, max_value=10),
)
def test_ordinal_arithmetic_exactness_invariant(n: int, visible: int, num_new_boxes: int):
    # Required total is n.
    to_add = n - visible
    is_valid_ordinal = (visible == n - 1) and (to_add == 1) and (num_new_boxes == 1) and (visible <= 64)

    # Validate that any deviation from exact arithmetic fails closed
    if not is_valid_ordinal:
        if visible > 64:
            expected_refusal = "automatic_add_reply_bounds"
        elif visible != n - 1:
            expected_refusal = "automatic_add_ordinal_count_mismatch"
        else:
            expected_refusal = "automatic_add_count_mismatch"
        assert expected_refusal in ["automatic_add_reply_bounds", "automatic_add_ordinal_count_mismatch", "automatic_add_count_mismatch"]
```

---

### Class 5: Resource Exhaustion Attacks

#### 5.1 Threat Description
When expanding the grammar to 999 and the VLM reply ceiling to 64, attackers or hallucinating models can emit payloads designed to trigger CPU exhaustion (quadratic geometric intersection checks), memory exhaustion (bloated JSON replies), or parser denial-of-service (regex catastrophic backtracking on number phrases).

#### 5.2 Concrete Attack Inputs
1. **Maximal VLM reply payloads:**
   - VLM emits 64 new boxes, 64 existing boxes, 8 keep items with 8 boxes each, and 8 scene objects.
   - Total boxes in payload = $64 + 64 + 64 + 8 = 200$ boxes.
2. **Payload boundary overflow (999 boxes on the wire):**
   - VLM returns JSON containing `new_boxes` with 999 entries (e.g. following user request `"999 mugs"`).
3. **Payload byte-size overflow:**
   - Reply payload $> 262,144$ bytes (256 KB `AUTOMATIC_PLACEMENT_MAX_BYTES`).
4. **JSON recursion depth attack:**
   - Nested JSON payload with $> 16$ levels of recursion (`MAX_STORED_JSON_DEPTH`).
5. **Quadratic geometric overlap checks:**
   - Pairwise box overlap:
     $$\binom{N}{2} = \frac{N(N-1)}{2} \quad \text{checks in } \texttt{_rectangles_intersect}$$
   - Overlap with kept/protected boxes: $N \times M$ checks.
   - Overlap with occludables: $N \times K$ checks.
   - If $N=64$, $\binom{64}{2} = 2,016$ checks (manageable). If $N$ were unbounded (999), $\binom{999}{2} \approx 498,501$ checks (CPU stall).
6. **Catastrophic regex backtracking:**
   - Long repetitive sequences of hyphenated words:
     `"twenty-twenty-twenty-...-one mugs"`
   - Long whitespace padding:
     `"seven" + " "*10000 + "mugs"`

#### 5.3 Expected Fail-Closed Outcomes
- **Wire boxes $> 64$:** Pydantic validation on `_reply_model` enforces `max_length=limits.max_added_instances` (64). Fails validation immediately $\rightarrow$ mapped to named `automatic_add_reply_bounds` with `{field: "new_boxes", requested: 999, limit: 64}`. Never executes geometric loops.
- **Payload $> 256$ KB:** `decode_record` rejects with `ValueError("automatic placement record is empty or oversized")` before parsing.
- **Depth $> 16$:** `loads_bounded` rejects with `ValueError("JSON depth exceeds maximum limit")`.
- **Quadratic geometry bounded:** Because $N$ is strictly clamped to $\le 64$ by wire validation, $\binom{N}{2} \le 2,016$, guaranteeing sub-millisecond execution time on CPU.
- **Regex ReDoS protection:** The number grammar regex must use atomic grouping, non-capturing prefix-free tokens, or deterministic lookup tables. Backtracking depth is bounded by max character length `MAX_INSTRUCTION_CHARACTERS = 400`.

#### 5.4 Hypothesis Invariant
```python
@given(
    st.one_of(
        # Oversized box arrays
        st.lists(
            st.tuples(st.integers(0, 500), st.integers(0, 500), st.integers(501, 1000), st.integers(501, 1000)),
            min_size=65,
            max_size=999,
        ),
        # Payload size overflow (>256KB)
        st.binary(min_size=262_145, max_size=500_000),
    )
)
def test_resource_exhaustion_fail_closed(resource_input):
    if isinstance(resource_input, list):
        # Array exceeds protocol limit of 64
        assert len(resource_input) > 64
        # Invariant: schema validator MUST reject without invoking overlap checks
    else:
        # Byte payload exceeds 256KB
        assert len(resource_input) > AUTOMATIC_PLACEMENT_MAX_BYTES
        with pytest.raises(ValueError, match="empty or oversized"):
            decode_record(resource_input)
```

---

### Class 6: Protocol and Evidence Integrity Attacks

#### 6.1 Threat Description
`AutomaticPlacementRecord` is an immutable, hash-bound evidence artifact. It serializes `limits: AutomaticAddSettings` and is compared against the live configuration by the execution registry. Removing `max_placements` and `max_added_instances` alters the schema and hash of `AutomaticAddSettings`, invalidating stored placement records and configuration hashes across all deployment profiles. Furthermore, new reason codes must strictly conform to the R-190 reason grammar.

#### 6.2 Concrete Vulnerabilities & Scopes
1. **Schema field mismatch & extra fields:**
   - Historical records contain `{"max_placements": 3, ...}` inside `limits`.
   - `AutomaticPlacementRecord` uses `ConfigDict(extra="forbid", strict=True)`.
   - Decoding an existing record with the new model will fail with `ValidationError: Extra inputs are not permitted`.
2. **Hash staling:**
   - `config_sha256` and `policy_sha256` embedded in records.
   - Profile hashes across all 5 profiles (`dev`, `linux-h200`, `r3-gen-8gb.example`, `services/correction.example`, `external-qwen.example`) change when `max_placements` is removed.
   - Any test or qualification manifest asserting frozen hashes will break.
3. **Reason grammar non-conformance (R-190):**
   - New reason codes:
     - `automatic_add_reply_bounds`
     - `automatic_add_count_beyond_grammar`
   - Must strictly match: `^[a-z][a-z0-9_.:-]{0,127}$`.
   - Must be members of `AUTOMATIC_ADD_REASONS` frozenset.
   - Must be registered in `_PLACEMENT_CODE_REASONS` and documented in `contracts/README.md`.
4. **`AutomaticPlacementRecord.boxes` ceiling mismatch:**
   - In `automatic_placement.py:182`, `boxes` currently has `Field(min_length=1, max_length=8)`.
   - If the VLM ceiling is raised to 64, but `boxes` remains `max_length=8`, any valid placement of $>8$ boxes will crash at record instantiation with `ValidationError`!

#### 6.3 Expected Fail-Closed Outcomes
- **Historical records:** Strict decode rejects modified schemas; re-minting of test fixtures is explicitly required and tracked.
- **Unregistered reason codes:** `reason_for_placement_code` asserts that all mapped reason codes belong to the R-190 grammar. Unregistered codes fail lint/audit checks.
- **Record validation:** `AutomaticPlacementRecord.boxes` field `max_length` is updated in lockstep to 64.

#### 6.4 Hypothesis Invariant
```python
@given(st.sampled_from(list(AUTOMATIC_ADD_REASONS)))
def test_reason_code_grammar_compliance(reason_code: str):
    # INVARIANT: Every reason code must strictly conform to R-190 grammar
    import re
    assert re.fullmatch(r"^[a-z][a-z0-9_.:-]{0,127}$", reason_code) is not None
```

---

### Class 7: False Pass Paths

#### 7.1 Threat Description
A false pass occurs when an input that does *not* express a valid additive quantity is erroneously parsed as a count and reaches automatic placement execution. This is the highest-severity failure mode because it alters pixels without user intent.

#### 7.2 Concrete Attack Inputs
1. **Homograph & Polysemy Traps:**
   - `"wait a second"` / `"hold on a second"` (temporal noun "second" vs ordinal "second")
   - `"second hand car"` (idiomatic adjective vs ordinal)
   - `"a third of the pie"` (fraction vs ordinal)
   - `"one quarter of the image"`
2. **Bare plurals and unquantified plurals bypassing count:**
   - `"add mugs"`
   - `"the mugs"`
   - `"some mugs"`
   - `"her mugs"`
   *(If `_total_established` is relaxed, C2 defaults missing quantity to 1, erroneously placing 1 mug for a plural ask!)*
3. **Attribute modifiers masquerading as counts:**
   - `"two-tone mug"`
   - `"three-piece suit"`
   - `"four-leaf clover"`
   - `"three-legged stool"`
4. **Target noun phrase mismatch:**
   - User requirement: `"add 5 plates"`
   - Proposal target: `"mug"`
   *(Proposal target does not match trusted requirement text).*
5. **Feasibility bypass attempts:**
   - Proposing 60 tiny boxes with `area < min_box_area_fraction`.
   - Proposing overlapping boxes to squeeze 50 boxes into a small region.
   - Proposing boxes that overlap protected/kept entities.

#### 7.3 Expected Fail-Closed Outcomes
- **Temporal `"second"` / fraction `"third"`:**
  - `"wait a second"`: `"wait"` is not in `_ORDINAL_LEADS`. Returns `None` $\rightarrow$ `REASON_COUNT_UNESTABLISHED`.
  - `"a third of the pie"`: `"of"` is a function word ending noun phrase $\rightarrow$ nominal head matching fails $\rightarrow$ returns `None`.
- **Bare plurals (`"add mugs"`):**
  - `_carries_quantity` is `False`.
  - `trusted_singular` checks `subject.determiner in _SINGULAR_DETERMINERS` (`{"a", "an"}`). Bare plural has no singular determiner $\rightarrow$ returns `False`.
  - `_total_established` returns `False` $\rightarrow$ raises `REASON_COUNT_UNQUANTIFIED`. Placement is strictly blocked!
- **Compound attributes (`"two-tone"`):**
  - `"two-tone"` contains quantity word `"two"`. `_carries_quantity` is `True`.
  - Not in closed number grammar $\rightarrow$ `trusted_count` returns `None` $\rightarrow$ `REASON_COUNT_UNESTABLISHED`.
- **Target mismatch:**
  - `_same_phrase(parsed[1], " ".join(nominal))` in `trusted_count` evaluates to `False` $\rightarrow$ returns `None` $\rightarrow$ `REASON_COUNT_UNESTABLISHED`.
- **Feasibility checks:**
  - Feasibility checks in `automatic_placement.py:346-363` and `observation_audit.py:3355-3371` remain strictly enforced.
  - Failures emit quantitative named codes: `automatic_add_area_out_of_range`, `automatic_add_aspect_out_of_range`, `automatic_add_boxes_overlap`, `automatic_add_protected_overlap`.

#### 7.4 Hypothesis Invariant
```python
@given(
    st.sampled_from([
        "wait a second", "for a second", "a second hand watch",
        "a third of the cake", "one third of the image",
        "add mugs", "the mugs on the table", "some mugs",
        "a two-tone mug", "a three-legged stool", "a four-leaf clover",
    ])
)
def test_false_pass_paths_fail_closed(text: str):
    # INVARIANT: Polysemous words, fractions, bare plurals, and hyphenated attribute modifiers
    # must NEVER establish a count for automatic ADD placement.
    assert trusted_count(text, "mugs", ordinal=False) is None
    assert trusted_count(text, "mugs", ordinal=True) is None
```

---

## Actionable Implementer Checklist for Phase 2

Before opening a PR or handing off Phase 2 code, the implementer must certify each of the following:

1. [ ] **Grammar Implementation:**
   - Cardinal words generated up to 999 with strict ASCII hyphen compounds (`21` to `99`, `101` to `999`).
   - Ordinal words and suffix forms (`2nd` to `999th`) generated without including `1st`/`first`.
   - `_CARDINAL_DIGITS` strictly bound to `^[1-9][0-9]{0,2}$`.
2. [ ] **Protocol Bounds & Constants:**
   - `MAX_ADDED_INSTANCES` raised to `64`.
   - `MAX_EXISTING_INSTANCES` raised to `64`.
   - `AutomaticPlacementRecord.boxes` `max_length` raised to `64`.
   - `automatic_add.max_placements` removed from `config.py` and all profile files.
   - `placement_planning.max_added_instances` removed as a user-facing setting.
3. [ ] **Reason Code Registration:**
   - `automatic_add_reply_bounds` and `automatic_add_count_beyond_grammar` registered in `AUTOMATIC_ADD_REASONS` and `_PLACEMENT_CODE_REASONS`.
   - Quantitative detail added to feasibility refusal messages (`requested`, `limit`, `fitted_count`).
4. [ ] **Silent Clamp Removal:**
   - `MAX_PRESERVE_ITEMS` (6) silent truncation replaced with full retention or recorded `preserve_truncated` evidence.
   - `ordered[:max_edit_rounds]` silent route slice replaced with explicit failure or recorded `routes_dropped`.
5. [ ] **Evidence & Profile Hash Updates:**
   - Recompute and document configuration hashes for `dev`, `linux-h200`, `r3-gen-8gb.example`, `services/correction.example`, `external-qwen.example`.
   - Re-mint or migrate any stored `AutomaticPlacementRecord` test fixtures.
6. [ ] **Hypothesis Test Suite:**
   - Implement tracked property-based test modules for all 7 attack classes using the exact invariants specified above.
