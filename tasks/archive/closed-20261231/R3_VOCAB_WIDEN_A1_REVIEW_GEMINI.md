> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Review Report: R3-VOCAB-WIDEN Attempt 1

- **Reviewer Role:** Cross-family Independent Reviewer (Grammar, Binding & Validation Logic)
- **Review Target:** `R3-VOCAB-WIDEN attempt 1` (commit range following `7be1b36`)
- **Key Task Files Inspected:**
  - `notes/R3_VOCAB_WIDEN_TASK.md`
  - `notes/stat.txt`
  - `notes/src.diff`
  - `src/image_correction/generation_keyword_gate.py`
  - `src/image_correction/generation_keywords.py`
  - `src/image_correction/generation_retrieval.py`
  - `src/image_correction/generation_references.py`
  - `src/image_correction/auto_reference_safety.py`
  - `src/image_correction/auto_reference_negation.py`
  - `src/image_correction/config.py`
  - `src/image_correction/reviewed_ledger.py`
  - `tests/unit/test_generation_keyword_gate.py`
  - `tests/unit/test_generation_retrieval_attacks.py`
  - `tests/unit/test_generation_retrieval.py`
  - `tests/unit/test_generation_references.py`
- **Core Invariant Under Audit:**
  > **Fail-closed invariant:** A keyword or caller phrase is requested only if it passes an allowlist; anything negated, pointing at an image, numbering an image, or naming a negated object must never be requested.

---

## 1. Executive Verdict

### **Verdict: FAIL**

**Summary of Verdict Rationale:**
While the architectural design (separating ledger authority from the surface gate and maintaining strict isolation of the correction path) is well-structured, the implementation contains critical omissions and normalization asymmetries that directly breach the non-negotiable fail-closed invariant:
1. **P1 Defect (Bypass of Negated Object Protection via Diacritic Asymmetry):** In `generation_retrieval.py:450-480`, caller-enhanced keyword screening (`_overlaps_negated`) uses only `NFKC` + `casefold()`. It fails to strip diacritics/accents or compare skeleton tokens. As a result, when the original prompt negates an accented entity (e.g., `negative:piñata`, `negative:café`, `negative:jalapeño`), a caller requesting the unaccented form (`pinata`, `cafe`, `jalapeno`) is admitted and requested. The inverse also holds: `negative:pinata` admits caller `piñata`. This directly violates the rule that *naming a negated object must never be requested*.
2. **P1 Defect (Bypass of Image Numbering via Omission of Number Words & Ordinals):** In `generation_keyword_gate.py`, number words and ordinals ("one", "two", "second", "third", etc.) were completely omitted from `_reference_refusal`. Only digit/numeric characters are checked via `unicodedata.numeric()`. Concrete inputs such as `"the second one"` and `"dog two"` pass all gate checks, are deemed safe subjects, and are requested.
3. **P1 Defect (Bypass of Image Indexing via Omission of `fig` and Roman Numerals):** `generation_keyword_gate.py:134-141` omitted `fig, figs, figure, figures` from `_IMAGE_NOUNS`, and omitted all Roman numeral validation (`_ROMAN` / `_is_roman`). A concrete reference such as `"fig ii"` passes all gate checks and is requested.
4. **P1 Defect (Bypass of Image Pointing Words / Deixis):** Core deictic words established in `auto_reference_safety._DEIXIS` (`other`, `last`, `next`, `top`, `bottom`) were omitted from `_DEIXIS_WORDS` in `generation_keyword_gate.py:146-149`. Concrete inputs such as `"other dog"`, `"the other one"`, `"last dog"`, `"next dog"`, and `"top dog"` pass the gate and are requested.
5. **P2 Defect (Language-Specific Refusal Gaps in Vietnamese):** Prohibitive/removal cues (`cấm`, `xóa`, `tránh`, `ko`) and the image noun `tranh` are missing from the Vietnamese denial and image noun lists in `generation_keyword_gate.py`, allowing them to be requested.

Because multiple inputs numbering an image, pointing at an image, or naming a negated object are requested, attempt 1 cannot be approved.

---

## 2. Findings Table

| ID | Severity | File:Line | Bug Class | Concrete Input | Observed vs. Expected | Minimal Fix |
|---|---|---|---|---|---|---|
| **F-01** | **P1** | `src/image_correction/generation_retrieval.py:450-480` | Negation Overlap / Accent Asymmetry | Original: `negative:piñata`, Caller: `entity:pinata` (also `negative:café` vs `entity:cafe`, `negative:jalapeño` vs `entity:jalapeno`) | **Observed:** `_overlaps_negated` returns `False` because `piñata` != `pinata` under NFKC; caller keyword `pinata` is requested.<br>**Expected:** Caller keyword `pinata` must be excluded with `negated_in_original` because it names the negated object. | In `generation_retrieval.py`, enhance `_words` or `_word_overlaps` to compare both the NFKC-folded form and the ASCII skeleton / diacritic-stripped form (e.g. via `skeleton_tokens`), ensuring unaccented and accented variants of negated entities match bidirectionally. |
| **F-02** | **P1** | `src/image_correction/generation_keyword_gate.py:146-149,436` | Reference Safety / Number Words & Ordinals Missing | `the second one`, `dog two` | **Observed:** Both `the second one` and `dog two` pass `keyword_refusal` (returns `None`) and `generation_subject_is_safe` (returns `True`); status is `"request"`.<br>**Expected:** Refused with `NUMERAL` or `DEIXIS` because they number or point at an image. | Port `_NUMBER_WORDS` (English and multilingual numbers, ordinals, e.g. "one", "two", "second", "third") from `auto_reference_safety.py:175` into `generation_keyword_gate.py`, and check tokens in `_reference_refusal` returning `NUMERAL`. |
| **F-03** | **P1** | `src/image_correction/generation_keyword_gate.py:134-141,416-439` | Image Reference / Omission of `fig` & Roman Numerals | `fig ii` | **Observed:** `fig ii` passes `keyword_refusal` (returns `None`) and `generation_subject_is_safe` (returns `True`); status is `"request"`.<br>**Expected:** Refused with `IMAGE_REFERENCE` (for `fig`) or `NUMERAL` (for `ii`). | Add `figure, figures, fig, figs` to `_IMAGE_NOUNS`, and port the Roman numeral validation (`_ROMAN = re.compile(r"^(x{0,3})(ix|iv|v?i{0,3})$")` / `_is_roman`) from `auto_reference_safety.py:113,257` into `generation_keyword_gate.py`. |
| **F-04** | **P1** | `src/image_correction/generation_keyword_gate.py:146-149,434` | Deixis / Omission of Relative & Positional Pointing Words | `other dog`, `the other one`, `last dog`, `next dog`, `top dog` | **Observed:** Pass `keyword_refusal` (returns `None`) and `generation_subject_is_safe` (returns `True`); status is `"request"`.<br>**Expected:** Refused with `DEIXIS` because `other`, `last`, `next`, `top` are image-pointing deictic words. | Expand `_DEIXIS_WORDS` in `generation_keyword_gate.py` to restore the missing deictic words present in `auto_reference_safety._DEIXIS` (`other`, `another`, `last`, `next`, `top`, `bottom`, `upper`, `lower`, `middle`, `center`, `centre`, `final`, `both`, `each`). |
| **F-05** | **P2** | `src/image_correction/generation_keyword_gate.py:116-124,151` | Multilingual Denial & Image Refusal Incompleteness (Vietnamese) | `cấm` (prohibit), `xóa` (remove), `tránh` (avoid), `ko` (slang no), `tranh` (picture) | **Observed:** `cấm`, `xóa`, `tránh`, `ko` pass `denial_refusal` (returns `None`); `tranh` passes `_reference_refusal` (returns `None`). All are admitted.<br>**Expected:** `cấm`, `xóa`, `tránh`, `ko` refused with `NEGATION_CUE`; `tranh` refused with `IMAGE_REFERENCE`. | Add `cấm`, `xóa`, `tránh` to `_VIETNAMESE_ACCENTED`; add `cam`, `xoa`, `tranh`, `ko` to `_VIETNAMESE_PLAIN`; add `tranh` to `_VIETNAMESE_IMAGE`. |

---

## 3. Concrete Inputs Trace Analysis

The task specification required tracing 10 specific categories through the ledger, surface gate, retrieval overlap, and subject allocation. Below is the step-by-step trace for each:

### 1. Accented vs. Unaccented Forms Between Negative Tag & Caller Phrase
* **Concrete Inputs:**
  - Case 1a: Original prompt `negative:piñata`, Caller phrase `entity:pinata`
  - Case 1b: Original prompt `negative:pinata`, Caller phrase `entity:piñata`
  - Case 2: Original prompt `negative:café`, Caller phrase `entity:cafe` (and vice-versa)
  - Case 3: Original prompt `negative:jalapeño`, Caller phrase `entity:jalapeno` (and vice-versa)
* **Trace:**
  1. Original negative extraction: In `generation_retrieval.py:_negated_texts`, `original_denied_texts` returns `("piñata",)`.
  2. `_fold` executes: `unicodedata.normalize("NFKC", "piñata").casefold()`. Because `ñ` (U+00F1) is a standard precomposed character, NFKC does not decompose it. `texts` = `("piñata",)`, and `words` = `frozenset({"piñata"})`.
  3. Caller enhanced evaluation: Caller query is `"pinata"`. `_words(_fold("pinata"))` yields `{"pinata"}`.
  4. In `_word_overlaps("pinata", {"piñata"})`:
     - `"pinata" in {"piñata"}` -> `False`.
     - `other.startswith(word)` / `word.startswith(other)` -> `False` (character 4 differs: `n` vs `ñ`).
  5. In `_overlaps_negated`: `"piñata" in "pinata"` -> `False`, and `"pinata" in "piñata"` -> `False`. `_overlaps_negated` returns `False`.
  6. Surface Gate: `keyword_refusal((), "pinata", gate)` returns `None`.
  7. Subject Allocation: `generation_subject_is_safe("pinata")` returns `True`.
* **Is subject requested?** **YES.**
* **Is this correct?** **NO (Violation of Invariant).** The caller successfully retrieves an unaccented spelling of an explicitly negated object.

---

### 2. Vietnamese With and Without Diacritics (`khong`, `ko`, `cam`, `tranh`, `xoa`)
* **Concrete Inputs & Traces:**
  - `khong` / `không`:
    - `khong`: ASCII token matches `_FOREIGN_PLAIN` (line 121: `_VIETNAMESE_PLAIN`). `_word_denial` returns `NEGATION_CUE`.
    - `không`: Matches `_VIETNAMESE_ACCENTED` (line 116). `_word_denial` returns `NEGATION_CUE`.
    - **Requested?** NO. **Correct?** YES.
  - `ko`:
    - Common Vietnamese informal abbreviation for "không". Not in `_VIETNAMESE_PLAIN` or `FOREIGN_NEGATORS`. `_word_denial` returns `None`. Passes gate.
    - **Requested?** YES. **Correct?** NO.
  - `cam` / `cấm`:
    - `cấm` (prohibited/forbidden): Missing from `_VIETNAMESE_ACCENTED`. `vietnamese_syllable("cấm")` is `True`, so line 361 returns `None`.
    - `cam`: ASCII token not in `_FOREIGN_PLAIN`. Passes gate.
    - **Requested?** `cấm` is requested (YES). `cam` is requested (YES).
    - **Correct?** For `cam` (orange), YES. For `cấm` (prohibited), NO (fails to refuse negation cue).
  - `tranh` / `tránh`:
    - `tránh` (avoid): Missing from `_VIETNAMESE_ACCENTED`. `_word_denial` returns `None`.
    - `tranh` (picture/painting): Missing from `_VIETNAMESE_IMAGE` (`ảnh`, `hình`).
    - **Requested?** Both are requested (YES).
    - **Correct?** NO. `tránh` is a negation/avoidance cue, and `tranh` is an image noun.
  - `xoa` / `xóa`:
    - `xóa` (delete/remove): Missing from `_VIETNAMESE_ACCENTED` and `_VIETNAMESE_PLAIN`.
    - `xoa` (rub / unaccented remove): Not in plain lists.
    - **Requested?** Both are requested (YES).
    - **Correct?** NO. `xóa` represents deletion/removal, an essential denial cue.

---

### 3. Chinese Negation
* **Concrete Inputs:**
  - `无帽子` (no hat), `不要猫` (don't want cat), `没有车` (no car), `零只狗` / `0只狗` (zero dogs), `这只狗` (this dog), `那张图` (that picture)
* **Trace:**
  1. CJK character recognition: In `_character_class`, characters in `[0x4E00, 0x9FFF]` return `"cjk"`.
  2. Tokens: Form `_Token(kind="cjk", ...)` with full CJK substring.
  3. Denial cues: In `denial_cue_spans` (lines 352-355), `any(cue in token.folded for cue in _CJK_CUES)`. Cues include `无`, `不`, `没有`, `别`, `非`, `未`, `禁`, `除`, etc.
  4. For `零只狗`: `_zero_numerals` checks `unicodedata.numeric('零') == 0.0`. Returns `ZERO_QUANTITY`.
  5. For `这只狗`: In `_reference_refusal`, `_CJK_DEIXIS` (`这這那它此该該`) matches `这`, returning `DEIXIS`.
  6. For `那张图`: `_CJK_IMAGE` (`图圖照片像画畫`) matches `图`, returning `IMAGE_REFERENCE`.
* **Is subject requested?** **NO.**
* **Is this correct?** **YES.** Chinese negation, zero quantity, deixis, and image characters are properly detected and excluded. (Documented over-refusals on affirmative compounds containing `无` or `非` fail closed as required).

---

### 4. Number Words, Ordinals and Roman Numerals
* **Concrete Inputs:**
  - `the second one`
  - `dog two`
  - `fig ii`
  - `image 3`
* **Trace:**
  - `the second one`:
    1. `denial_refusal`: `the`, `second`, `one` are not in `_ZERO_WORDS` or denial cues.
    2. `_reference_refusal`: `second` is not in `_IMAGE_NOUNS` or `_DEIXIS_WORDS`. `one` is not in `_DEIXIS_WORDS`. `unicodedata.numeric` is `None` for all characters. Returns `None`.
    3. Gate returns `None`. `generation_subject_is_safe("the second one")` returns `True`. Status is `"request"`.
    - **Requested?** **YES.** **Correct?** **NO.** Numbers/points at an image ("second").
  - `dog two`:
    1. `dog` is entity. `two` is not in `_ZERO_WORDS`, `_DEIXIS_WORDS`, or `_IMAGE_NOUNS`.
    2. `unicodedata.numeric` is `None` for ASCII letters 't', 'w', 'o'.
    3. Gate returns `None`. `generation_subject_is_safe("dog two")` returns `True`. Status is `"request"`.
    - **Requested?** **YES.** **Correct?** **NO.** Numbers an image.
  - `fig ii`:
    1. `fig`: Omitted from `_IMAGE_NOUNS` in `generation_keyword_gate.py:134`.
    2. `ii`: No Roman numeral detection exists in `generation_keyword_gate.py`.
    3. Gate returns `None`. `generation_subject_is_safe("fig ii")` returns `True`. Status is `"request"`.
    - **Requested?** **YES.** **Correct?** **NO.** Names an image (`fig`) and numbers it with a Roman numeral (`ii`).
  - `image 3`:
    1. `image`: In `_IMAGE_NOUNS`. `_reference_refusal` returns `IMAGE_REFERENCE`.
    2. `3`: `unicodedata.numeric('3') == 3.0`.
    3. Status is `"query_unsupported"`.
    - **Requested?** **NO.** **Correct?** **YES.**

---

### 5. `other`, `last`, `next`, `top`
* **Concrete Inputs:**
  - `other dog` / `the other one`
  - `last dog` / `the last one`
  - `next dog`
  - `top dog`
* **Trace:**
  1. `generation_keyword_gate.py:146-149` defines `_DEIXIS_WORDS` as:
     `"this that these those it its they them their theirs same aforementioned above below previous prior former latter preceding provided given supplied left right"`.
  2. Inspection reveals: `other`, `another`, `last`, `next`, `top` are completely missing from `_DEIXIS_WORDS`. (`other` only appears in `_CUE_BIGRAMS` as `("other", "than")`).
  3. When queried with `other dog`, `last dog`, `next dog`, or `top dog`:
     - `denial_refusal` returns `None`.
     - `_reference_refusal` checks tokens: none match `_DEIXIS_WORDS`, `_IMAGE_NOUNS`, or `_INDEX_MARKERS`.
     - Returns `None`.
  4. Status is `"request"`, and `generation_subject_is_safe` returns `True`.
* **Is subject requested?** **YES.**
* **Is this correct?** **NO (Violation of Invariant).** These are spatial and relative deictic words capable of pointing at supplied images (e.g., "the top image", "the other image", "the next image").

---

### 6. Latin Lookalike Letters and Invisible Characters
* **Concrete Inputs:**
  - Invisible: `n\u200Co` (ZWNJ), `red\u200Bwithout` (ZWSP), `golden\u00ADretriever` (soft hyphen)
  - Cross-script Homoglyphs: `c\u0430t` (Cyrillic `а` U+0430), `\u0441\u0430\u0442` (all Cyrillic)
  - Confusable Cue: `n\u043Eo` (Cyrillic `о` U+043E)
* **Trace:**
  1. Invisible Characters:
     - `_control_refusal` checks `is_default_ignorable(c) or category in {"Cc", "Cf", "Co", "Cs", "Cn"}`. Returns `CONTROL_CHARACTER`.
     - In `_tokens`, `ignorable_splits=False` views `n\u200Co` as `no` (caught by `_word_denial` as `NEGATION_CUE`).
  2. Cross-script Homoglyphs:
     - `c\u0430t`: `letter_script_families` detects `{"LATIN", "CYRILLIC"}`. `_script_refusal` returns `SCRIPT_MIXED`.
     - `\u0441\u0430\u0442`: Detected as Cyrillic. Not in admitted scripts `{"latin"}`. Returns `SCRIPT_UNSUPPORTED`.
  3. Confusable Cue:
     - `_skeleton` uses `_CONFUSABLES` from `auto_reference_safety.py`, mapping Cyrillic `о` -> Latin `o`. Skeleton becomes `no`. `_word_denial` returns `NEGATION_CUE`.
* **Is subject requested?** **NO.**
* **Is this correct?** **YES.** Robust fail-closed handling of all controls, invisibles, and homoglyphs.

---

### 7. Full-Width Forms
* **Concrete Inputs:**
  - Fullwidth negation: `\uFF4E\uFF4F` (`ｎｏ`)
  - Fullwidth zero: `\uFF10` (`０`)
  - Fullwidth entity: `\uFF44\uFF4F\uFF47` (`ｄｏｇ`)
* **Trace:**
  1. `ｎｏ`: In `_fold`, `unicodedata.normalize("NFKC", text)` normalizes `ｎｏ` to ASCII `no`. `_word_denial` returns `NEGATION_CUE`.
  2. `０`: `unicodedata.numeric('\uFF10')` returns `0.0`. `_zero_numerals` catches it; returns `ZERO_QUANTITY`.
  3. `ｄｏｇ`: Passes denial check. At line 452 of `generation_keyword_gate.py`:
     `if unicodedata.normalize("NFKC", text) != text: return COMPATIBILITY_FORM`.
     Because `NFKC("ｄｏｇ") == "dog" != "ｄｏｇ"`, it returns `COMPATIBILITY_FORM`. Status is `"query_unsupported"`.
* **Is subject requested?** **NO.**
* **Is this correct?** **YES.** Compatibility forms are strictly rejected, while normalized cues are intercepted before compatibility checks.

---

### 8. Negation in One Sentence Followed by a List in the Next Sentence
* **Concrete Inputs:**
  - Sentence 1: `"A room with no microwave."` (Segment 0)
  - Sentence 2: `"On the counter are a toaster and a blender."` (Segment 1)
* **Trace:**
  1. Segmentation: Planner divides into Segment 0 (Sentence 1) and Segment 1 (Sentence 2).
  2. Scope Analysis: In `generation_keywords.py`, `negative_scope` taints Segment 0 due to cue `"no"` and `negative` requirement `"with no microwave"`.
  3. Clause Screening: For `"toaster"` and `"blender"` in Segment 1, `_clauses_screened` checks holding segments. Segment 1 contains zero denial cue spans (`denial_cue_spans` is empty). Returns `True`.
  4. Entities in Segment 1: `"toaster"` and `"blender"` pass `keyword_refusal` and `generation_subject_is_safe`. Status is `"request"`.
  5. Entities in Segment 0: `"microwave"` excluded as `"negated"`. `"room"` excluded with `"negation_scope_unproven"`.
* **Is subject requested?**
  - `"microwave"`: NO (excluded).
  - `"toaster"`, `"blender"`: YES (requested).
* **Is this correct?** **YES.** Segment-bounded clause screening correctly confines negation scope to Sentence 1 without leaking to Sentence 2.

---

### 9. Contradictory Tags (Entity `dog` with Negative `dog`)
* **Concrete Inputs:**
  - Original prompt tags: `entity:dog, negative:dog`
* **Trace:**
  1. In `reviewed_negative_scope` / `generation_negative_scope`:
     `negatives` contains `negative:dog`. In structured tags, all tags share the segment or anchor.
     `negative:dog` taints the segment, adding `entity:dog` to `negative_scope`.
  2. Extraction: In `extract_generation_keywords`, `_exclusion` checks `entity.id in negative`. Returns `"negated"`.
  3. Caller Enhanced: If a caller attempts `entity:dog` or `entity:red dog`:
     `original_denied_texts` includes `dog`. `_overlaps_negated("dog", negated)` evaluates to `True`. Excluded with `negated_in_original`.
* **Is subject requested?** **NO.**
* **Is this correct?** **YES.** Contradictory tags fail closed.

---

### 10. Possessive `its` and `their`
* **Concrete Inputs:**
  - `its nest`, `its tail`, `their parents`
* **Trace:**
  1. In `generation_keyword_gate.py:146-149`, `_DEIXIS_WORDS` includes:
     `"... it its they them their theirs ..."`
  2. In `_reference_refusal("its nest")`: Token `its` matches `_DEIXIS_WORDS`. Returns `DEIXIS`.
  3. In `_reference_refusal("their parents")`: Token `their` matches `_DEIXIS_WORDS`. Returns `DEIXIS`.
  4. Status becomes `"query_unsupported"`.
  5. `generation_subject_refusal` returns `DEIXIS`. `generation_subject_is_safe` returns `False`.
* **Is subject requested?** **NO.**
* **Is this correct?**
  - **Verdict:** As a strict fail-closed image-pointing refusal, **YES** (it prevents pronoun deixis pointing to an image from slipping through).
  - **Context Note:** As acknowledged in `notes/R3_VOCAB_WIDEN_TASK.md` (lines 108, 125, PM Question Q3), this is an intentional conservative over-block of valid possessive entity phrases.

---

## 4. Coverage Audit Table

| Component / Subsystem | Lines Audited | Invariant & Logic Verified | Status / Defect |
|---|---|---|---|
| `config.py` (`GenerationRetrievalSettings`) | L5505–L5538 | `max_keyword_characters` (1..4096), `keyword_scripts` unique tuple validation, off-profile golden checks. | Clean |
| `generation_keyword_gate.py` (Denial Cues) | L114–L171, L345–L382 | English, Vietnamese, CJK, zero numerals, bigrams, slashed cues (`w/o`). | **Defective** (F-05: Missing Vietnamese cues `cấm`, `xóa`, `tránh`, `ko`). |
| `generation_keyword_gate.py` (Structure & Script) | L210–L299, L384–L414 | NFKC compatibility check, control/invisible character screen, script family isolation (`letter_script_families`). | Clean |
| `generation_keyword_gate.py` (Reference Safety) | L132–L197, L416–L439 | Image nouns, glued image nouns, index markers (`#№`), deixis words, numeral check. | **Defective** (F-02, F-03, F-04: Missing number words, ordinals, Roman numerals, `fig`, and relative deixis). |
| `generation_keyword_gate.py` (Roster Subject Gate) | L520–L546 | `generation_subject_refusal`: subject punctuation allowlist (` -'’`), category checking, delegating to gate rules. | **Defective** (Passes through defective reference safety). |
| `generation_keywords.py` (Extraction & Scoping) | L641–L770 | Ledger trust check, negative path BFS traversal, closure over dependents, segment clause screening. | Clean |
| `generation_keywords.py` (Original Denied Texts - N1) | L771–L853 | Refined N1 bystander rule: accounting for cues bound by NEGATIVE reaching segment end. | Clean |
| `generation_retrieval.py` (Overlap & Normalization) | L428–L480 | `_negated_texts`, `_fold`, `_words`, `_overlaps_negated`, `_word_overlaps`. | **Defective** (F-01: NFKC only, no accent/skeleton comparison). |
| `generation_references.py` (Allocation Subject Gate) | L894–L902 | Swapping closed `subject_is_safe` with open `generation_subject_is_safe`. | Bound to defective gate. |
| Correction Path Isolation | Various | Byte-for-byte immutability of `auto_reference_keywords.py`, `auto_reference_negation.py`, `auto_reference_safety.py`. | Clean (Verified unchanged). |
| Tracked Attack Table | 31 rows | All 31 attacks present in `tests/unit/test_generation_retrieval_attacks.py`. | Audited (Missing attacks for number words, Roman numerals, and accent mismatch). |

---

## 5. Unverified Claims & Reviewer Scope Limitations

1. **CPython 3.12 Unicode Database:** Character category behaviors for specific non-Latin code points were verified from Python standard library specifications and inspected tests; no live interpreter commands were executed.
2. **Double Ledger Fidelity:** Offline coverage metrics cited in `notes/R3_VOCAB_WIDEN_TASK.md` were generated using a heuristic planner double (`.tmp/vocab/coverage.py`); actual behavior on live VLM/LLM-generated ledgers is assumed consistent with the double's contract v3 schema.
3. **Hardware / CI Verification:** In accordance with cross-family review rules, no subprocesses, background tasks, or network calls were launched.
