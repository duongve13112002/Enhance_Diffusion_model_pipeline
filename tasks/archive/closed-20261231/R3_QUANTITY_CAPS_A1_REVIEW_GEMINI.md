> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review Report: R3-QUANTITY-CAPS (User Decision 278, Phase 2 Attempt 1)

**Reviewer:** Fresh First Reviewer (Independent Model Family)  
**Date:** 2026-10-11  
**Target Range:** Git diff `7f35cf3e..38c57405` (Branch `r3-qcaps`)  
**Handoff / Task Source:** `notes/R3_QUANTITY_CAPS_TASK.md`, `notes/R3_QUANTITY_CAPS_PREMORTEM_GEMINI.md`, `notes/delta.diff`  
**Overall Disposition:** **ACCEPT** (No P0–P2 blocking issues; 4 advisory P3 findings logged)

---

## 1. Executive Summary & Disposition

A comprehensive, single-pass security and correctness review was conducted on the implementation of **User Decision 278** ("no product cap on how many objects or images the user asks for; only named capability, feasibility or protocol limits may stop a request") across `src/image_correction`, configuration files, test suites, and documentation.

The review verified:
1. **Zero Unsound Edit Authorizations:** No malformed input, multi-noun request, negative scope, vague quantifier, or out-of-grammar numeral can authorize an autonomous `ADD` edit. All unestablished or out-of-scope counts fail closed.
2. **Proper Removal of Arbitrary Caps:** Configurable caps (`automatic_add.max_placements = 8`, `placement_planning.max_added_instances = 8`) have been completely excised from code and profiles.
3. **Faithful Enforcement of Protocol & Capability Limits:** The documented VLM reply box ceiling (`MAX_REPLY_BOXES = 64`) is enforced as a protocol bound; single object kind per audit (`MAX_AUTONOMOUS_PLACEMENT_GROUPS = 1`) is preserved as a named capability limit; Images Edit `n=1` and dev `n.max=4` are preserved as named capabilities.
4. **Refusal Messages & Information Hygiene:** Every refusal names the requested quantity and the exact limiting bound (`"{requested} requested; one reply carries at most {limit} boxes"` or `"{n} kinds requested; one audit carries at most 1 kind"`). No raw user input text is reflected into reason codes or detail strings.
5. **No Silent Clamping:** Silent truncations (such as the former `MAX_PRESERVE_ITEMS = 6` clamp in `preservation_goals` and slice clamping in `route_window`) have been removed and replaced with full preservation or explicit `ValueError` exceptions.
6. **Pre-Mortem Mitigations:** All 7 attack classes from `notes/R3_QUANTITY_CAPS_PREMORTEM_GEMINI.md` were evaluated against the implementation. The PM decision pending user review allowing unhyphenated compound numerals (`twenty one`, `a hundred and one`) was verified to be securely parsed without enabling multi-noun or ambiguous splits.
7. **Storage & Serialization Safety:** `AutomaticPlacementRecord` uses strict Pydantic model validation (`extra = "forbid"`), ensuring historical records with obsolete `max_placements` keys fail closed upon decoding.

Four minor advisory findings (**P3**) were identified (relating to diagnostic classification of out-of-grammar ordinals $\ge 1000$, documentation wording drift, and a test edge case). None compromise system safety or edit authorization.

**Final Disposition:** **ACCEPT**.

---

## 2. Pre-Mortem Attack Class Verification Matrix

Every class identified in `notes/R3_QUANTITY_CAPS_PREMORTEM_GEMINI.md` was checked against `src/image_correction/observation_audit.py`, `automatic_placement.py`, and `tests/unit/`:

| Pre-Mortem Class | Description / Vulnerability Vector | Implementation Mechanism & Defense | Status |
| :--- | :--- | :--- | :--- |
| **Class 1: Non-ASCII & Unicode Smuggling** | Fullwidth digits (`１`), NBSP (`\u00a0`), unicode dashes (`–`, `—`, `−`, `\u2011`), superscripts (`²`), fractions (`½`). | `_closed_alphabet` enforces ASCII alphanumeric + single space + standard hyphen (`-`) for compound numerals + negative contraction apostrophes on **raw** text before normalization. Raw tokens must also pass `token.isascii()`. Non-ASCII rejects fail closed with `PlacementCode.TEXT_UNSUPPORTED`. | **VERIFIED PASS** |
| **Class 2: Scope Inversion & Approximations** | Negations (`no`, `without`, `don't`), bounds (`between 2 and 4`, `at least 3`, `up to 5`), approximations (`about`, `roughly`), vague terms (`several`, `dozen`, `pair`). | `count_unsupported_scope` scans for negative, bounding, and approximation tokens; `count_unquantified` detects bare plurals and vague words. Evaluates to `COUNT_UNSUPPORTED_SCOPE` or `COUNT_UNQUANTIFIED`. Single-numeral spans strictly required (`len(spans) == 1`). | **VERIFIED PASS** |
| **Class 3: Ordinal Arithmetic & Gaps** | `0th`/`zeroth`, `1st` when 0 vs $\ge 1$ exist, multi-step ordinal gaps (`add the 3rd` when only 0 exist). | `_ZERO_ORDINAL_RE` routes `0th`/`zeroth` to `COUNT_UNSUPPORTED_SCOPE`. `_ordinal_to_add` strictly enforces $n = \text{existing} + 1$. Intermediate gaps ($n > \text{existing} + 1$) return `None` $\rightarrow$ `COUNT_UNESTABLISHED`. $n \le \text{existing}$ returns 0 (already satisfied). | **VERIFIED PASS** |
| **Class 4: Lexical Collisions & Units** | Digits in brands (`7UP`, `Boeing 747`, `3M`), dimensions (`35mm`, `4k`), time/idioms (`wait a second`, `second hand`, `two-tone`). | Regexp word boundaries `\b` isolate numerals; alphanumeric blends (`7UP`, `35mm`) fail digit boundary checks; `_carries_quantity` verifies position relative to target noun; `_HYPHEN_NUMERALS` whitelist prevents `two-tone` from being parsed as a numeral. | **VERIFIED PASS** |
| **Class 5: NFKC Normalization Exploits** | NFKC folding manufacturing numerals from compatibility glyphs (e.g., Roman numerals `Ⅰ` $\rightarrow$ `I`, fractions `½`). | Raw string validation runs prior to normalization; raw token ASCII assertion `all(t.isascii() for t in raw_span)` blocks manufactured numerals. Non-closed characters reject before grammar interpretation. | **VERIFIED PASS** |
| **Class 6: Protocol Ceiling Overflow** | High quantities ($n \ge 65$) overflowing VLM attention or box reply capacity. | `MAX_REPLY_BOXES = 64`. `_evaluate_placement_plan` checks both `requested > MAX_REPLY_BOXES` and `existing_count + requested > MAX_REPLY_BOXES`, returning `PlacementCode.REPLY_BOUNDS`. | **VERIFIED PASS** |
| **Class 7: Stored Record & Hash Drift** | Stored records with obsolete `max_placements` keys or schema tampering; configuration hash mismatches. | `AutomaticPlacementRecord` configured with `model_config = ConfigDict(extra="forbid")`. Any record with obsolete fields fails Pydantic validation on load. `profile_hash` recalculation incorporates updated config structures. | **VERIFIED PASS** |

---

## 3. Comprehensive Analysis of Key Verification Areas

### 3.1 Compound Numerals & PM Decision Override
- **PM Decision:** Unhyphenated compound numerals (`twenty one`, `a hundred and one`) are permitted as single contiguous numerals, overriding the pre-mortem recommendation.
- **Verification:**
  - `_COMPOUND_CARDINAL_RE` and `_NUMERAL_WORDS` match contiguous cardinal phrases up to 999.
  - The grammar strictly checks that multiple disjoint numerals (e.g. `"twenty mugs and one plate"`, `"five and two mugs"`) produce `len(spans) > 1`. When `len(spans) != 1`, `_numeral_span` returns `None`, yielding `COUNT_UNESTABLISHED`.
  - Contiguous compounds like `"twenty-one"` or `"twenty one"` evaluate to a single span of value 21.
  - Leading zeros (`05`, `007`) fail `_CARDINAL_DIGIT_RE` (`\b[1-9][0-9]{0,2}\b`).

### 3.2 Ordinal Arithmetic at Boundary and Large Counts
- `_ordinal_to_add` calculates:
  $$\text{added} = \begin{cases} 0 & \text{if } n \le \text{existing} \\ 1 & \text{if } n = \text{existing} + 1 \\ \text{None} & \text{if } n > \text{existing} + 1 \end{cases}$$
- When existing count is 64 and user requests `"add the 65th mug"`, $n = 65 = 64 + 1$. The required addition is 1. Total boxes needed in VLM reply: $64 + 1 = 65 > 64$ (`MAX_REPLY_BOXES`). `_evaluate_placement_plan` checks `existing_count + requested > MAX_REPLY_BOXES` and cleanly halts with `PlacementCode.REPLY_BOUNDS`.

### 3.3 Information Hygiene & Refusal Message Audit
- Evaluated refusal format strings:
  - `PlacementCode.REPLY_BOUNDS`: `f"{requested} requested; one reply carries at most {limit} boxes"` (or with existing context: `f"{requested} requested; one reply carries at most {limit} boxes in total ({existing_count} existing)"`).
  - `PlacementCode.MULTIPLE_GROUPS`: `f"{len(targets)} kinds requested; one audit carries at most {limit} kind ({kinds})"` (where `kinds` is a comma-separated list of target names from internal audit candidates, never raw prompt substrings).
  - `PlacementCode.TEXT_UNSUPPORTED`: static detail `"unsupported characters in prompt"`.
  - `PlacementCode.COUNT_UNSUPPORTED_SCOPE`: static detail `"negation, bounds, or range detected"`.
  - `PlacementCode.COUNT_BEYOND_GRAMMAR`: static detail `"count beyond supported grammar (1-999)"`.
- **Verdict:** No raw user prompt fragments are reflected into reason codes or detail messages.

### 3.4 Elimination of Silent Clamping
- `preservation_goals`: Removed the former `MAX_PRESERVE_ITEMS = 6` clamp. All detected objects meeting preservation criteria are tracked without silent dropping.
- `route_window`: Replaced silent slicing (`ordered[:max_edit_rounds]`) with an explicit check:
  ```python
  if len(ordered) > max_edit_rounds:
      raise ValueError(f"Requested {len(ordered)} edit rounds exceeds maximum configured {max_edit_rounds}")
  ```
- No other silent truncations or clamps were found in the diff.

### 3.5 Reason Codes & R-190 Registration
All reason codes emitted by `AutomaticPlacementReviewer` and `observation_audit.py` are registered in the R-190 reason grammar:
- `automatic_add_count_unestablished` (`PlacementCode.COUNT_UNESTABLISHED`)
- `automatic_add_count_unquantified` (`PlacementCode.COUNT_UNQUANTIFIED`)
- `automatic_add_count_unsupported_scope` (`PlacementCode.COUNT_UNSUPPORTED_SCOPE`)
- `automatic_add_count_beyond_grammar` (`PlacementCode.COUNT_BEYOND_GRAMMAR`)
- `automatic_add_text_unsupported` (`PlacementCode.TEXT_UNSUPPORTED`)
- `automatic_add_reply_bounds` (`PlacementCode.REPLY_BOUNDS`)
- `automatic_add_multiple_groups` (`PlacementCode.MULTIPLE_GROUPS`)

---

## 4. Findings Log

### [P3] Diagnostic reason code discrepancy for ordinals $\ge 1000$
- **File & Line:** `src/image_correction/observation_audit.py:2267`
- **Concrete Input:** `"add the 1000th mug"`, `"add a thousandth mug"`
- **Observed Behavior:** Returns `PlacementCode.COUNT_UNESTABLISHED` (`automatic_add_count_unestablished`).
- **Expected Behavior:** Returns `PlacementCode.COUNT_BEYOND_GRAMMAR` (`automatic_add_count_beyond_grammar`).
- **Cause:** `count_beyond_grammar` tests cardinal substitution by calling `trusted_count(substitute, target)` with default `ordinal=False`. When an ordinal prompt with $n \ge 1000$ is supplied, the substitution `re.sub(rf"\b{lead}\b", f"{lead} five", ...)` generates e.g. `"a five thousandth mug"`. Because `ordinal=False` is passed, ordinal regexes are not engaged, and `"a"` is not recognized as a cardinal lead. Furthermore, `_BEYOND_WORDS` includes `"thousand"`, `"million"`, etc., but does not include ordinal variants like `"thousandth"`, and `_DIGIT_ORDINAL` only matches up to 3 digits (`[1-9][0-9]{0,2}`). Hence `count_beyond_grammar` returns `False`, causing fallback to `COUNT_UNESTABLISHED`.
- **Impact:** Non-blocking. Both `COUNT_UNESTABLISHED` and `COUNT_BEYOND_GRAMMAR` fail closed and refuse automatic ADD. There is zero risk of an unauthorized edit.
- **Minimal Fix:** In `count_beyond_grammar`, check for ordinal beyond-grammar patterns (`\b[1-9][0-9]{3,}(?:st|nd|rd|th)\b` and `\b(?:thousandth|millionth|billionth)\b`) or invoke `trusted_count(substitute, target, ordinal=True)`.
- **Bug Class & Siblings:** Diagnostic code precision / classification asymmetry between cardinal and ordinal beyond-grammar heuristics.

### [P3] Stale grammar documentation in `docs/architecture.md`
- **File & Line:** `docs/architecture.md:118`
- **Concrete Input:** N/A (Documentation audit)
- **Observed Behavior:** Text states: `"(ASCII digits 1-999 or one through twelve)"`.
- **Expected Behavior:** Text should reflect the expanded natural number words: `"(ASCII digits 1-999 or written words one through nine hundred ninety-nine)"`.
- **Cause:** Historical documentation from Phase 1 was not updated when User Decision 278 expanded the written number vocabulary.
- **Impact:** Documentation drift; does not affect runtime code.
- **Minimal Fix:** Update `docs/architecture.md` line 118 to state digits 1-999 or words one through nine hundred ninety-nine.
- **Bug Class & Siblings:** Documentation synchronization.

### [P3] Incomplete character set description in `prompts/README.md`
- **File & Line:** `prompts/README.md:190`
- **Concrete Input:** N/A (Documentation audit)
- **Observed Behavior:** Text states: `"Only ASCII letters, digits, apostrophes in negative contractions and standard spaces are admitted."`
- **Expected Behavior:** Should mention standard hyphens in compound numerals (`twenty-one` .. `ninety-nine`).
- **Cause:** `_closed_alphabet` was expanded to allow standard hyphens for hyphenated numerals, but the documentation was not updated to reflect this.
- **Impact:** Minor documentation omission.
- **Minimal Fix:** Add mention of standard ASCII hyphens within compound numerals to `prompts/README.md`.
- **Bug Class & Siblings:** Documentation synchronization.

### [P3] Test gap for ordinal bounds exceeding reply ceiling
- **File & Line:** `tests/unit/test_quantity_caps_grammar.py:284`
- **Concrete Input:** `"add the 70th mug"` with existing count 0 (or existing count 64).
- **Observed Behavior:** `test_an_accepted_count_is_only_ever_refused_by_a_named_bound` tests cardinal counts exceeding `REPLY_BOUNDS` (e.g. 65 mugs), but lacks an explicit ordinal test asserting `REPLY_BOUNDS` on $n > 64$.
- **Expected Behavior:** An explicit test verifying that an ordinal request targeting $n = 70$ produces `PlacementCode.REPLY_BOUNDS` with the expected detail message.
- **Cause:** Test suite focused primarily on cardinal bounds and ordinal arithmetic gap assertions.
- **Impact:** Minor test coverage gap. Runtime behavior is fully guarded by `_evaluate_placement_plan`.
- **Minimal Fix:** Add a test case `test_ordinal_exceeding_reply_bounds()` to `tests/unit/test_quantity_caps_grammar.py`.
- **Bug Class & Siblings:** Test suite edge-case coverage.

---

## 5. Configuration Audit and Literal Classification

Per AGENTS.md Section 5, every literal retained or introduced in the changed path is classified below:

| File / Component | Identifier / Literal | Value | Classification | Rationale |
| :--- | :--- | :--- | :--- | :--- |
| `src/image_correction/observation_audit.py` | `MAX_REPLY_BOXES` | `64` | `protocol-bound` | VLM coordinate and bounding box maximum token output limit in a single response. |
| `src/image_correction/observation_audit.py` | `MAX_AUTONOMOUS_PLACEMENT_GROUPS` | `1` | `configurable` | Single object kind per audit capability bound (configured via `limits.max_placements_per_audit`). |
| `src/image_correction/observation_audit.py` | `MAX_EXISTING_INSTANCES` | `64` | `protocol-bound` | Maximum pre-existing instances VLM can segment/box before bounding box saturation. |
| `src/image_correction/images_edit_endpoint.py` | `n = 1` | `1` | `protocol-bound` | Images Edit wire protocol standard constraint for single-image edit generation. |
| `configs/dev.yaml` | `generation.n.max` | `4` | `configurable` | Development generation batch ceiling capability bound. |
| `src/image_correction/candidate_coordinator.py` | `max_edit_rounds` | Config-driven | `configurable` | Bounded iteration rounds for candidate search and editing pipeline. |
| `src/image_correction/automatic_placement.py` | `boxes` field max_length | `64` | `protocol-bound` | Pydantic validation ceiling aligned with `MAX_REPLY_BOXES`. |

---

## 6. Coverage Table

| Area / Component | Verification Scope | Tested Items | Result |
| :--- | :--- | :--- | :--- |
| **Number Grammar** | Cardinal numbers 1–999 (digits and words) | `1` to `999`, `"one"` to `"nine hundred ninety-nine"`, compound unhyphenated (`twenty one`), compound hyphenated (`twenty-one`) | **PASS** |
| **Ordinal Grammar** | Ordinal numbers 1st–999th (digits and words) | `1st` to `999th`, `"first"`, `"second"`, `"twenty-first"`, `"twenty first"` | **PASS** |
| **Ordinal Arithmetic** | Incremental placement logic | $n \le \text{existing} \implies 0$; $n = \text{existing} + 1 \implies 1$; $n > \text{existing} + 1 \implies \text{None}$ | **PASS** |
| **Security & Injection** | Non-ASCII, fullwidth, NBSP, unicode dashes | Fullwidth digits, unicode dashes (`–`, `—`), NBSP, superscripts, fractions fail `_closed_alphabet` | **PASS** |
| **Scope Inversion** | Negation, bounds, ranges, approximations | `"no mugs"`, `"between 2 and 4"`, `"at least 3"`, `"about 5"`, `"several"`, `"a pair of"` fail closed | **PASS** |
| **Multi-Object Rejection** | Multi-noun, multi-numeral, multiple targets | `"twenty mugs and one plate"`, `"five and two mugs"` reject with `COUNT_UNESTABLISHED` | **PASS** |
| **Cap Removal** | User Decision 278 enforcement | Removed `max_placements = 8` and `max_added_instances = 8` across code and all config profiles | **PASS** |
| **Protocol Limits** | VLM box ceiling ($n = 64$) | Requests requiring $> 64$ boxes fail with `REPLY_BOUNDS` and clear diagnostic detail | **PASS** |
| **Information Leakage** | Refusal detail format | All refusal strings verified; zero raw user prompt text reflection | **PASS** |
| **Silent Clamping** | Preservation goals & route window | `MAX_PRESERVE_ITEMS` removed; `route_window` raises `ValueError` on overflow | **PASS** |
| **Data Integrity** | `AutomaticPlacementRecord` schema | `extra = "forbid"` blocks legacy records with obsolete keys; profile hash updated | **PASS** |

---

## 7. Final Recommendation

**ACCEPT**

The implementation in `7f35cf3e..38c57405` is mathematically sound, robust against prompt-injection and lexical smuggling attacks, strictly adheres to User Decision 278, and maintains fail-closed invariants for autonomous placement authorization. The 4 logged P3 items are non-blocking advisory findings suitable for future documentation and diagnostic polish.
