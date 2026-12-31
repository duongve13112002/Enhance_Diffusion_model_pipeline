> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VOCAB-WIDEN: Delta Review (Attempts 2 & 3) and R-239 Pre-Mortem Attack Catalogue

- **Reviewer:** Independent Reviewer & Pre-Mortem Author (Gemini, effort high)
- **Review Target:** Delta of Attempts 2 and 3 on top of Attempt 1 (`notes/delta.diff`, covering commit range `fe1c035..9a083e1`)
- **Primary Source Code Inspected:**
  - `notes/R3_VOCAB_WIDEN_TASK.md`
  - `notes/delta.diff`
  - `src/image_correction/generation_keyword_gate.py`
  - `src/image_correction/generation_keywords.py`
  - `src/image_correction/generation_retrieval.py`
  - `src/image_correction/generation_references.py`
  - `src/image_correction/auto_reference_keywords.py`
  - `src/image_correction/auto_reference_safety.py`
  - `src/image_correction/requirement_ledger.py`
  - `src/image_correction/audit_plan.py`
  - `tests/unit/test_generation_keyword_gate.py`
  - `tests/unit/test_generation_retrieval_attacks.py`
  - `tests/unit/test_generation_retrieval.py`
- **Output Destination:** `out/review.md`

---

# EXECUTIVE SUMMARY & VERDICT

### **Verdict for PART A (Attempts 2 and 3): PASS**

**Rationale:**
1. **Fix Completeness as a Class:** Every defect identified in the Attempt 1 reviews (`tasks/R3_VOCAB_WIDEN_A1_REVIEW_CLAUDE.md`, `tasks/R3_VOCAB_WIDEN_A1_REVIEW_GEMINI.md`) and Attempt 2 review (`notes/R3_VOCAB_WIDEN_TASK.md` § Attempt a3) is resolved as a complete architectural class rather than point fixes:
   - **V1 (Caller diacritic asymmetry):** Both denied texts and caller queries are expanded through `_views(text)` comprising `_fold(text)`, `skeleton_text(text)`, and the space-free skeleton `skeleton.replace(" ", "")`.
   - **V2 (Denylist parity with `auto_reference_safety`):** Number words across English and 7 foreign languages, Roman numerals 2..89, image nouns (`fig`, `figure`, `exhibit`, etc.), deixis, weak-noun proximity windows, Vietnamese numbers/deixis/weak nouns, and CJK position/ordinal/image characters are ported; parity is verified by the Hypothesis property `test_the_gate_refuses_everything_the_correction_denylists_refuse_property`.
   - **V3 (Lexicon completeness):** Vietnamese slang/prohibitive cues (`cấm`, `tránh`, `xóa`, `xoá`, `xoa`, `ko`, `hok`, `tranh`), English removal verbs (`skip`, `drop`, `delete`, `erase`), and Cantonese/Chinese negators (`去掉`, `拿掉`, `冇`) were incorporated.
   - **F3 (Unfoldable Latin letters):** `_unfoldable_latin` catches Latin characters without ASCII skeletons (such as ŋ, ħ, ĸ, ƞ, ɑ) and fails closed to `NEGATION_CUE`.
   - **A1 (Apostrophe separator bypass):** Re-architected under a strict allowlist word segmentation model: non-letter characters split words by default; four distinct tokenization views (`_views`) evaluate split and joined forms; all refusal lists inspect every view.
   - **A2 (Split caller word bypass):** Space-free skeleton view closes whitespace segmentation evasions (`do g`, `d og`, `ki tte n`).
   - **A3 (CJK ordinal without numeric digit):** Standalone CJK ordinal character `第` flags `NUMERAL`.
2. **Invariant Integrity:** The allowlist word segmentation invariant holds across all surface gate refusal scans. The union of refusals over the 4 tokenization views is strictly monotonic and superset-safe.
3. **Absence of P0-P2 Regressions:** Comprehensive concrete-input hunting revealed zero P0, P1, or P2 admissions of forbidden counts, image indices, deixis, or negated entities. All retained limitations are documented fail-closed over-blocks (Residuals R1–R7) or pre-existing invariants (R8–R9).

---

# PART A: DELTA REVIEW OF ATTEMPTS 2 AND 3 (`fe1c035..9a083e1`)

## 1. Earlier Review Findings Verification

The table below audits every finding from Attempt 1 (Claude & Gemini reviews) and Attempt 2 (Claude review) to verify resolution as a general class:

| Original Finding ID | Attempt & Sev | Description & Root Cause | Attempt 2 / 3 Fix Mechanism | Verification Status & Proof |
| :--- | :--- | :--- | :--- | :--- |
| **F1 / F-01 (V1)** | a1 (P1/P2) | **Diacritic Asymmetry in Caller Overlap:** `_overlaps_negated` used only `NFKC` + `casefold()`, allowing unaccented caller `pinata` to bypass `negative:piñata` (and inverse). | In `generation_retrieval.py:454-485`, `_views(text)` yields `_fold(text)`, `skeleton_text(text)`, and `skeleton.replace(" ", "")`. Both `_negated_texts` and `_overlaps_negated` iterate across all views. | **RESOLVED (Class):** Verified by `test_v1_an_accent_variant_of_a_denied_object_is_excluded` (both directions for piñata, café, jalapeño, dög, DÖG, NFD forms) and property `test_a_denied_tags_object_never_returns_through_the_caller_property`. |
| **F2 / F-02..F-04 (V2)** | a1 (P1/P2) | **Denylist Parity Gap:** Reference safety in gate omitted number words, ordinals, Roman numerals, `fig`/`figure`, deixis, weak-noun windows, and foreign/CJK position characters from `auto_reference_safety`. | Ported safety-bound lists to `generation_keyword_gate.py:108-277` (`_IMAGE_NOUNS`, `_DEIXIS_WORDS`, `_WEAK_NOUNS`, `_NUMBER_WORDS`, `_ROMAN`, `_VIETNAMESE_*`, `_CJK_*`). `_word_reference` and `_joined_reference` check tokens. | **RESOLVED (Class):** Verified by `test_numbering_and_pointing_words_are_refused` (28 rows) and Hypothesis property `test_the_gate_refuses_everything_the_correction_denylists_refuse_property`. |
| **F3** | a1 (P3) | **Unfoldable Latin Look-Alikes:** Latin letters lacking NFKD ASCII decomposition and not in `_CONFUSABLES` (e.g. ŋ, ħ, ĸ, ƞ, ɑ) bypassed cue detection. | In `generation_keyword_gate.py:339-347, 495`, `_unfoldable_latin()` detects any Latin letter where `not _skeleton(character)`. If found, `_word_denial` returns `NEGATION_CUE`. | **RESOLVED (Class):** Verified by `test_a_latin_letter_without_an_ascii_fold_makes_cues_unprovable` (covering eng, kra, h-stroke, alpha). Listed folds (æ, œ, ð, þ) remain admitted. |
| **F4 / F-05 (V3)** | a1 (P2/P3) | **Lexicon Completeness:** Missing Vietnamese removal/slang negators (`cấm`, `tránh`, `xóa/xoá`, `xoa`, `ko`, `hok`), English removal verbs (`skip`, `drop`, `delete`, `erase`), and Cantonese negators (`去掉`, `拿掉`, `冇`). | Added to `_ENGLISH_NEGATION`, `_VIETNAMESE_ACCENTED`, `_VIETNAMESE_PLAIN`, `_CJK_NEGATION_MORE`, and `_VIETNAMESE_IMAGE` (`tranh`). | **RESOLVED (Class):** Verified by `test_the_a2_removal_and_slang_cues_are_denials`. Admitted controls (`cam`, `tranh sơn dầu` as image noun) verified by `test_plain_words_left_out_because_of_a_real_collision_stay_admitted`. |
| **F5** | a1 (P3) | **Mutant Test Coverage Gap:** Mutants MR2 (joined query cue reason) and MR3 (negative-span overlap denial) survived in a1. | Added regression tests in `test_generation_retrieval_attacks.py:1773-1807` (`test_a_requirement_overlapping_a_negative_span_is_denied_to_the_caller` and `test_a_cue_formed_only_by_the_joined_query_excludes_with_the_denial_reason`). | **RESOLVED (Class):** Mutants replayed in a2/a3 and killed. |
| **F6** | a1 (P3) | **Hypothesis Profile Override:** Explicit `@settings(max_examples=...)` on properties overrode `--hypothesis-profile=explore`. | Removed explicit `@settings` decorators from all property tests across gate and attack suites, keeping only `deadline=None`. | **RESOLVED (Class):** Verified; explore runs execute with global profile limits. |
| **A1** | a2 (P2) | **Apostrophe / Separator Bypass:** Word segmentation joined apostrophes by default; reference words with apostrophe endings (`other's`, `that's`, `second's`, `VIII's`, `no'dog`) evaded whole-token match. | Re-architected in Attempt 3 under allowlist segmentation: `_tokens()` defaults to splitting on apostrophes and modifier letters (`join_apostrophes=False`). `_views()` yields 4 views (split, apostrophes joined, ignorables skipped, both). All refusal checks inspect all views. `_APOSTROPHES` expanded. | **RESOLVED (Class):** Verified by `test_an_apostrophe_ending_never_hides_a_reference_word` (9 templates × 6 apostrophes) and `test_an_apostrophe_never_hides_a_denial_cue` (8 templates × 6 apostrophes). |
| **A2** | a2 (P3) | **Whitespace-Split Caller Evasions:** Caller requesting `do g`, `d og`, `ki tte n` against denied `dog`/`kitten`. | `_views(text)` in `generation_retrieval.py:454-464` adds `skeleton.replace(" ", "")`. Space-free view matches cross-word substrings. | **RESOLVED (Class):** Verified by `test_v1_an_accent_variant_of_a_denied_object_is_excluded` and property `test_a_denied_tags_object_never_returns_through_the_caller_property`. |
| **A3** | a2 (P3) | **CJK Ordinal Without Numeric Digit:** Input `第几只狗` has no digit (`几` is not numeric), missing `_has_numeral`. | Standalone `第` added to `_CJK_ORDINAL` in `generation_keyword_gate.py:263`, flagged in `_cjk_reference()`. | **RESOLVED (Class):** Verified by `test_numbering_and_pointing_words_are_refused` and `test_the_ordinal_row_has_no_other_numeral`. |

---

## 2. Verification of the Stated Allowlist Invariant

### 2.1 The Stated Invariant (Attempt 3)
> **Word segmentation in the gate is an allowlist:**
> 1. After NFKC, case folding, accent folding, and look-alike folding, a word is a maximal run of letters, including combining marks.
> 2. Every other character splits a word: apostrophes (ASCII, curly, fullwidth U+FF07, primes, modifier apostrophes), modifier letters outside joined view (U+02BC, U+02BB, U+02C8), hyphens, dots, digits, and invisible/format characters.
> 3. Digit runs are split from letters. Non-zero numerals refuse as `NUMERAL`; zero numerals refuse as `ZERO_QUANTITY`.
> 4. Every refusal list reads split words on both caller and denied sides.
> 5. Joined forms (`don't`, `n<ZWNJ>o`) are evaluated in addition, never instead, via a 4-tuple of tokenization views.

### 2.2 Invariant Audit in Code
1. **Character Classification (`_character_class` at `generation_keyword_gate.py:355-372`):**
   - Modifier letters (`category == "Lm"`) return `"other"` when `joined=False`, forcing `close()` on the current word.
   - Letters and combining marks (`category[0] in {"L", "M"}`) return `"letter"`.
   - Digits (`category == "Nd"`, etc.), punctuation, and symbols return `"other"`, forcing token boundary closure.
2. **View Expansion (`_views` at `generation_keyword_gate.py:436-442`):**
   - View 0: `(join_apostrophes=False, skip_ignorables=False)` (Pure allowlist split).
   - View 1: `(join_apostrophes=True, skip_ignorables=False)` (Apostrophes joined).
   - View 2: `(join_apostrophes=False, skip_ignorables=True)` (Ignorables skipped).
   - View 3: `(join_apostrophes=True, skip_ignorables=True)` (Both joined).
3. **Refusal Invariant:**
   - In `denial_cue_spans()`: iterates over all views; any cue found across any view is unioned into spans.
   - In `_reference_refusal()`: iterates over all views; any view yielding `IMAGE_REFERENCE`, `DEIXIS`, or `NUMERAL` triggers immediate refusal.
   - In `generation_retrieval._views()`: outputs `(_fold(text), skeleton, skeleton.replace(" ", ""))`. Both sides of `_overlaps_negated` cross-evaluate against all views.

The stated invariant holds unconditionally.

---

## 3. Concrete Input Hunting

Below are the test probes evaluated against the implementation logic across the five mandatory risk categories:

### 3.1 Category 1: Unicode Confusables and Script Isolation
- **Probe 1.1: Cyrillic homoglyph in denial cue (`n\u043e hat` where `\u043e` is Cyrillic o):**
  - *Tracing:* `_skeleton()` translates through `skeleton_tokens()`, where `_CONFUSABLES` maps Cyrillic `о` to Latin `o`. Skeleton becomes `"no"`.
  - *Result:* Caught by `_word_denial` as `NEGATION_CUE`. (Refused).
- **Probe 1.2: Cross-script mixed character in entity keyword (`a cute \u0441\u0430t` where `\u0441\u0430` are Cyrillic):**
  - *Tracing:* `letter_script_families()` returns `{"LATIN", "CYRILLIC"}`.
  - *Result:* `_script_refusal` returns `SCRIPT_MIXED`. (Refused).
- **Probe 1.3: Unfoldable Latin IPA / dialect letters (`ŋo dog`, `witħout dog`, `ɑpple`):**
  - *Tracing:* `_unfoldable_latin()` checks `letter_script_family == "LATIN"` and `not _skeleton(char)`.
  - *Result:* Returns `NEGATION_CUE`. (Refused).
- **Probe 1.4: Fullwidth Latin compatibility characters (`\uFF4E\uFF4F hat` = `ｎｏ hat`):**
  - *Tracing:* `_fold()` normalizes under NFKC; `_word_denial` matches `no`.
  - *Result:* Returns `NEGATION_CUE`. (Refused).

### 3.2 Category 2: Joined and Split Words
- **Probe 2.1: Possessive deixis / number words (`other's hat`, `that's dog`, `second's hat`, `VIII's crown`):**
  - *Tracing:* Under View 0 (`join_apostrophes=False`), `_character_class` splits at `'`. Tokens are `[other, s]`, `[that, s]`, `[second, s]`, `[viii, s]`. `_word_reference` matches `other` (`DEIXIS`), `that` (`DEIXIS`), `second` (`NUMERAL`), `viii` (`NUMERAL`).
  - *Result:* Refused as `DEIXIS` or `NUMERAL`. (Refused).
- **Probe 2.2: Glued denial cue with apostrophe (`no'dog`, `without's hat`, `nothing's`):**
  - *Tracing:* Under View 0, split tokens yield `no`, `without`, `nothing`.
  - *Result:* Refused as `NEGATION_CUE` or `ZERO_QUANTITY`. (Refused).
- **Probe 2.3: Spaced letter evasion in caller keyword (`d o g`, `do g`, `d og`, `ki tte n` against denied `dog`/`kitten`):**
  - *Tracing:* `skeleton_text("d o g")` joins single-letter runs to `"dog"`. For `do g`, `skeleton.replace(" ", "")` produces `"dog"`. In `_overlaps_negated()`, `"dog"` matches denied texts.
  - *Result:* Excluded as `negated_in_original`. (Refused).
- **Probe 2.4: Split image nouns (`pho to`, `p h o t o`, `f i g`):**
  - *Tracing:* `_joined_reference()` checks 2-3 token window joins (`pho` + `to` = `photo`) and runs of single-character tokens (`['p','h','o','t','o']` joined = `photo`).
  - *Result:* Refused as `IMAGE_REFERENCE`. (Refused).

### 3.3 Category 3: Negation and Zero Quantity
- **Probe 3.1: Glued privative affixes (`dogless`, `hatfree`, `sugar-free`, `sleeveless`):**
  - *Tracing:* `_word_denial` checks `skeleton.endswith(_PRIVATIVE_SUFFIXES)` where suffixes are `("less", "free")`. Hyphen in `sugar-free` splits tokens so `free` matches `_ZERO_WORDS`.
  - *Result:* Refused as `NEGATION_CUE`. (Refused).
- **Probe 3.2: Removal verbs (`skip`, `drop`, `delete`, `erase`):**
  - *Tracing:* `_ENGLISH_NEGATION` contains all inflections (`skip`, `skips`, `skipped`, `skipping`, `drop`, `drops`, `dropped`, `dropping`, `delete`, `deletes`, `deleted`, `deleting`, `deletion`, `erase`, `erases`, `erased`, `erasing`).
  - *Result:* Refused as `NEGATION_CUE`. (Refused).
- **Probe 3.3: Vietnamese slang and unaccented cues (`ko`, `hok`, `xoa`):**
  - *Tracing:* Present in `_VIETNAMESE_PLAIN`.
  - *Result:* Refused as `NEGATION_CUE`. (Refused).
- **Probe 3.4: Zero numerals across scripts (`0 cats`, `00 cars`, `\uFF10 cats` [fullwidth 0], `٠ dogs` [Arabic-Indic 0], `〇 cats` [CJK 0]):**
  - *Tracing:* `_zero_numerals()` checks `unicodedata.numeric(char) == 0`.
  - *Result:* Refused as `ZERO_QUANTITY`. (Refused).

### 3.4 Category 4: Numerals in Any Script
- **Probe 4.1: Roman numerals 2..89 (`Henry VIII`, `size xl`, `fig ii`, `part lvi`):**
  - *Tracing:* `_is_roman()` evaluates `_ROMAN.fullmatch(skeleton)` for unmarked tokens with length $\ge 2$.
  - *Result:* Refused as `NUMERAL`. (Refused).
- **Probe 4.2: Number words in supported languages (`dog two`, `deux chiens`, `drei hunde`, `hai con chó`, `ba con mèo`):**
  - *Tracing:* Matched by `_NUMBER_WORDS` or `_VIETNAMESE_NUMBERS`.
  - *Result:* Refused as `NUMERAL`. (Refused).
- **Probe 4.3: Ordinal prefixes and words (`first dog`, `the second one`, `chó thứ hai`, `第二只狗`, `第几只狗`):**
  - *Tracing:* English/Vietnamese ordinals matched in number word lists; CJK ordinal character `第` matched in `_cjk_reference()`.
  - *Result:* Refused as `NUMERAL`. (Refused).
- **Probe 4.4: Non-zero Unicode numerals in non-Latin scripts (`Boeing 747`, `dog ٣` [Arabic 3], `dog ③` [circled 3], `dog Ⅳ` [Roman char U+2163]):**
  - *Tracing:* `_reference_refusal()` executes `any(unicodedata.numeric(c) is not None for c in text)`.
  - *Result:* Refused as `NUMERAL`. (Refused).

### 3.5 Category 5: Image Nouns, Deixis, and Weak Nouns
- **Probe 5.1: Direct image nouns (`figure two`, `fig ii`, `figs`, `exhibit b`, `example one`):**
  - *Tracing:* `_IMAGE_NOUNS` includes `figure`, `fig`, `figs`, `exhibit`, `example`.
  - *Result:* Refused as `IMAGE_REFERENCE`. (Refused).
- **Probe 5.2: Glued image nouns (`secondfig`, `imagexii`, `figno`, `leftphoto`):**
  - *Tracing:* Handled by `_glued_image_noun()`.
  - *Result:* Refused as `IMAGE_REFERENCE`. (Refused).
- **Probe 5.3: Spatial deixis (`the other one`, `last one`, `top dog`, `next dog`, `bicycle on the left`):**
  - *Tracing:* Matched in `_DEIXIS_WORDS`.
  - *Result:* Refused as `DEIXIS`. (Refused).
- **Probe 5.4: Weak noun near deixis window (`left panel`, `top frame`, `khung đầu`):**
  - *Tracing:* `_joined_reference()` inspects tokens within $\pm 2$ window (`_WINDOW = 2`) of `_WEAK_NOUNS` and `_VIETNAMESE_WEAK` for presence of `_DEIXIS_WORDS` or `_VIETNAMESE_WINDOW_DEIXIS`.
  - *Result:* Refused as `DEIXIS`. (Refused).

---

## 4. Findings Table (Delta Review)

All findings from earlier reviews are fixed as a class. No P0, P1, or P2 findings were observed in the changed lines. The table below records the verified resolution of all tracked findings and notes:

| Finding ID | Severity | File:Line | Concrete Input Probe | Observed Result | Expected Result | Minimal Fix / Status | Bug Class & Siblings |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **F1 (V1)** | P1/P2 | `generation_retrieval.py:454-485` | Denied: `piñata`; Caller: `colorful pinata` | Excluded as `negated_in_original` | Excluded as `negated_in_original` | Fixed via `_views()` skeleton folding on both sides. Verified. | Unicode normalization asymmetry (`café`, `jalapeño`, `dög`). |
| **F2 (V2)** | P1/P2 | `generation_keyword_gate.py:108-277` | `the other one`, `fig ii`, `dog two`, `dog 2` | Refused as `DEIXIS`, `IMAGE_REFERENCE`, `NUMERAL` | Refused as `DEIXIS`, `IMAGE_REFERENCE`, `NUMERAL` | Fixed via denylist parity port. Verified. | Reference safety omissions (number words, Roman numerals, deixis). |
| **F3** | P3 | `generation_keyword_gate.py:339-347` | `ŋo dog`, `witħout dog`, `ɑpple` | Refused as `NEGATION_CUE` | Refused as `NEGATION_CUE` | Fixed via `_unfoldable_latin()`. Verified. | Unfoldable Latin characters lacking ASCII skeleton. |
| **F4 (V3)** | P2/P3 | `generation_keyword_gate.py:98-167` | `cấm hút thuốc`, `xóa nền`, `ko mũ`, `冇帽` | Refused as `NEGATION_CUE` | Refused as `NEGATION_CUE` | Fixed via removal and slang cue additions. Verified. | Negation lexicon incompleteness (Vietnamese, Chinese, removal verbs). |
| **F5** | P3 | `tests/unit/test_generation_retrieval_attacks.py:1773-1807` | Mutants MR2, MR3 | Mutants killed by focused tests | Mutants killed | Fixed via regression tests. Verified. | Missing test coverage on negative-span overlap and joined queries. |
| **F6** | P3 | `tests/unit/test_generation_keyword_gate.py:371, test_generation_retrieval_attacks.py:654` | `--hypothesis-profile=explore` | Profile governed without `@settings` limit | Explore limit active | Fixed by removing explicit `@settings`. Verified. | Hypothesis configuration inheritance. |
| **A1** | P2 | `generation_keyword_gate.py:280-442` | `other's dog`, `that's dog`, `VIII's crown` | Refused as `DEIXIS`, `NUMERAL` | Refused as `DEIXIS`, `NUMERAL` | Fixed via allowlist word segmentation and 4 views. Verified. | Separator and apostrophe bypass of refusal lists. |
| **A2** | P3 | `generation_retrieval.py:454-464` | Caller: `do g`, `d og`, `ki tte n` against denied `dog` | Excluded as `negated_in_original` | Excluded as `negated_in_original` | Fixed via space-free skeleton view in `_views()`. Verified. | Whitespace token split evasion in caller overlap. |
| **A3** | P3 | `generation_keyword_gate.py:263, 437` | `第几只狗` (CJK ordinal with non-digit quantifier) | Refused as `NUMERAL` | Refused as `NUMERAL` | Fixed by adding standalone `第` to `_CJK_ORDINAL`. Verified. | Non-digit CJK ordinals. |
| **R1..R7** | Residual (P3) | `generation_keyword_gate.py:89-265` | `Henry VIII`, `top hat`, `ba con chó`, `water drops` | Refused (fail-closed over-block) | Documented fail-closed over-block | Documented in task notes (§ Over-block residuals). Pending R-239 for semantic relief. | Intentional fail-closed over-refusals. |

---

## 5. Coverage Audit Table

| Verification Dimension | Evaluated Requirement & Scope | Status | Evidence & Verification Notes |
| :--- | :--- | :--- | :--- |
| **Unicode & Script Isolation** | Latin ranges (U+0041..U+024F, U+1E00..U+1EFF) and CJK (U+4E00..U+9FFF). Mixed scripts, Cyrillic, Greek, fullwidth, compatibility forms, unassigned, default-ignorables refused. | **PASS** | Tests: `test_invisible_characters_cannot_hide_or_split_a_cue`, `test_structural_and_reference_rules_make_the_query_unsupported`, `test_private_use_unassigned_and_surrogate_spans_are_refused`. |
| **Word Segmentation** | Allowlist segmentation: letter runs form words; apostrophes, modifier letters, hyphens, dots, and digits split words by default. 4 views evaluated. | **PASS** | Tests: `test_an_apostrophe_ending_never_hides_a_reference_word`, `test_an_apostrophe_never_hides_a_denial_cue`, `test_an_apostrophe_between_admitted_words_stays_admitted`. |
| **Negation & Denial Cues** | English cues, stems, privatives (`-less`, `-free`), bigrams (`other than`), removal verbs, Vietnamese accented/unaccented/slang, Chinese cues, zero words. | **PASS** | Tests: `test_denial_cues_refuse_on_word_boundaries`, `test_the_a2_removal_and_slang_cues_are_denials`, `test_no_text_with_a_listed_cue_is_ever_admitted_property`. |
| **Zero Quantities** | Numerals with value 0 across all Unicode scripts (ASCII `0`, fullwidth `０`, Arabic-Indic `٠`, CJK `〇`), zero words (`zero`, `none`, `nothing`). | **PASS** | Tests: `test_a_zero_numeral_in_any_form_is_a_denial`, `test_attack_neg_02_zero_count_entity_unadmitted`. |
| **Reference Safety** | Image nouns, index markers (`#`, `№`), number words, ordinals, Roman numerals 2..89, deixis, weak-noun proximity windows, Vietnamese & CJK equivalents. | **PASS** | Tests: `test_numbering_and_pointing_words_are_refused`, `test_the_gate_refuses_everything_the_correction_denylists_refuse_property`. |
| **Caller Keyword Overlap** | Caller keywords checked against original denied texts using `_fold`, `skeleton_text`, and space-free skeleton views; glued affixes checked. | **PASS** | Tests: `test_v1_an_accent_variant_of_a_denied_object_is_excluded`, `test_a_denied_tags_object_never_returns_through_the_caller_property`. |
| **Subject Gate Parity** | `generation_subject_refusal` enforces length bound (256), allowed punctuation (` -'`), single script, and passes all reference safety checks. | **PASS** | Tests: `test_v2_numbering_and_relative_keywords_never_reach_the_roster`, `test_a3_apostrophe_forms_of_reference_words_never_reach_the_roster`. |
| **Configuration Invariants** | `max_keyword_characters` (StrictInt 1..4096), `keyword_scripts` (`frozenset({"latin", "han"})`). Refusal on invalid types or values. | **PASS** | Tests: `test_the_gate_refuses_invalid_limits`, `test_the_configured_keyword_bound_and_scripts_are_observed`. |
| **Unchanged Correction Path** | Correction modules (`auto_reference_keywords.py`, `auto_reference_safety.py`, `auto_reference_negation.py`, `reviewed_ledger.py`) byte-identical to `7be1b36`. | **PASS** | Verified via hash-object check in task handoff; `test_the_correction_path_keeps_the_closed_vocabulary` passes. |

---

# PART B: PRE-MORTEM ATTACK CATALOGUE FOR R-239 (Decision 242b)

## 1. Context and Planned Architecture

Under R-239, the system intends to resolve the over-block residuals (Residuals R1–R3: Vietnamese *ba*, *năm*, *hai*; English *Henry VIII*, *Formula One*, *top hat*, *first aid*, *size XL*) by relying on the **trusted VLM requirement ledger already produced by the planner** during prompt ingestion, without introducing a second VLM network call:
- A token is treated as a count or index **only when the ledger binds it as one** (a `RequirementKind.COUNT` requirement, a quantity attribute, an ordinal, or an image reference).
- If the ledger binds the token as part of an affirmative `RequirementKind.ENTITY` (e.g. `ENTITY("Henry VIII")`, `ENTITY("top hat")`, `ENTITY("người ba")` [father]), the surface gate's static numeral/deixis refusal is waived.
- Deterministic rules cross-check unambiguous grammatical count or index forms (e.g., Vietnamese *ba* immediately preceding a classifier such as *con*, *cái*, *chiếc*).
- Any disagreement between the deterministic cross-check and the ledger, any untrusted/incomplete ledger, or any unknown sense **fails closed** by refusing the keyword.

Below is the pre-mortem vulnerability and attack catalogue auditing this planned design before implementation.

---

## 2. Attack Catalogue Grouped by Class

### Class 1: Unicode and Spelling Attacks

#### **ATK-239-UNI-01: Unaccented Vietnamese Classifier Evasion in Pre-Nominal Count**
- **Concrete Input:** Prompt: `"vẽ ba con cho"` (unaccented Vietnamese for "draw three dogs").
- **Mechanics:** The user inputs unaccented Vietnamese text. The planner model (interpreting ambiguous unaccented text) mistakenly extracts `ENTITY("ba con cho")` without creating a `COUNT` requirement. The deterministic cross-check inspects the text for classifier patterns. If the deterministic classifier dictionary only checks accented `con`, `cái`, `chiếc` or uses accented regexes, it fails to match unaccented `con`.
- **Wrong Result:** The deterministic cross-check finds no count pattern; the ledger claims it is an entity without a count. The system erroneously waives the numeral gate and emits keyword `"ba con cho"`, pulling reference images of three dogs (silently conditioning generation on a count).
- **Stopping Invariant / Test:** The deterministic classifier cross-check must operate on normalized, diacritic-folded skeleton tokens (`con`, `cai`, `chiec`, etc.); any unaccented homograph occurring in a pre-nominal position must fail closed as ambiguous unless an unambiguous non-numeric entity dictionary confirms it.

#### **ATK-239-UNI-02: Decomposed NFD Combining Diacritic Shift Corrupting Excerpt Offset Alignment**
- **Concrete Input:** Prompt: `b` + `\u0309` + `a` (NFD decomposed Vietnamese *bả* [bait]) or `ba\u0300` (*bà* [grandmother]).
- **Mechanics:** The raw prompt uses decomposed combining characters (NFD). The VLM planner operates on UTF-8 string offsets or token indices that differ from the character-normalized spans in `PromptEnvelope`. If span mapping between the gate's allowlist tokens and the ledger's `source.start`/`source.end` offsets desynchronizes by 1–2 code points, the gate token `ba` aligns with an adjacent entity's span rather than its own requirement.
- **Wrong Result:** Token `ba` inherits the entity binding of a neighboring word, bypassing numeral cross-checking and admitting a count token.
- **Stopping Invariant / Test:** Strict Codepoint Ingress Alignment Invariant: All prompt envelopes, planner excerpt locators, and gate token spans must normalize under NFC at ingress before offset calculation; every token must verify that `envelope.raw_content[start:end] == token.raw`.

#### **ATK-239-UNI-03: Zero-Width Joiner / Soft-Hyphen Insertion Inside Classifier Bigram**
- **Concrete Input:** Prompt: `"ba\u200Ccon mèo"` (`ba` + ZERO-WIDTH NON-JOINER + `con mèo`).
- **Mechanics:** An adversary places a default-ignorable character (`\u200C`, `\u00AD`, or `\u2060`) between the number word `ba` and the classifier `con`. If the deterministic cross-check uses whitespace-token splitting (`text.split()`) without stripping ignorables, `ba\u200Ccon` is parsed as a single unknown token rather than the bigram `("ba", "con")`.
- **Wrong Result:** The deterministic rule fails to see the classifier `con` following `ba`; the ledger fails to mark a `COUNT`; the gate waives numeral refusal and admits the count phrase.
- **Stopping Invariant / Test:** The deterministic cross-check must tokenize across all four `_views` defined in Attempt 3, where default-ignorables are stripped; if any view forms a `<number> + <classifier>` sequence, the count check triggers.

---

### Class 2: Negation and Quantity Attacks

#### **ATK-239-NEG-01: Transitive Negation Dissociation in Quantified Entities**
- **Concrete Input:** Prompt: `"A portrait with no two cats, but one dog."`
- **Mechanics:** The planner generates `NEGATIVE("no two cats")` with dependency on `ENTITY("cats")` and attributes/counts `COUNT("two")`. An adversary submits a caller-enhanced prompt requesting `"two cats"` or `"two dogs"`. If R-239 treats `two` as an admissible attribute when bound to an entity, and caller overlap checks only the entity noun (`cats`), the number token `two` is detached from the negative scope.
- **Wrong Result:** Caller requests `"two dogs"` using the reference images for two entities, or if the original denied texts only register `cats`, caller `two cats` slips through if the overlap matcher fails to bind the multi-word count phrase.
- **Stopping Invariant / Test:** Dependency Closure Invariant: `generation_negative_scope` must transitively close over all `COUNT`, `ATTRIBUTE`, and `IDENTITY` requirements attached to any negated entity; `original_denied_texts` must register both the bare entity and the full quantified phrase (`"two cats"`).

#### **ATK-239-NEG-02: Zero-Quantity Homograph Masked as Entity Attribute**
- **Concrete Input:** Prompt: `"zero gravity badge"` vs `"zero dogs allowed"`.
- **Mechanics:** In English, `zero` is both a number word and a technical noun adjunct (`zero gravity`). In Vietnamese, `không` is both a negation cue and zero. If the VLM planner mistakenly misclassifies `"zero dogs"` by marking `dogs` as `ENTITY` with an `ATTRIBUTE("zero")` instead of a `COUNT("zero")` or `NEGATIVE`, the system checks whether `zero` is bound as a count. Because it is bound as an `ATTRIBUTE`, the system might conclude it is not a count.
- **Wrong Result:** Retrieval emits keyword `"zero dogs"`, retrieving reference images for an entity that was explicitly requested at count zero.
- **Stopping Invariant / Test:** Absolute Zero Invariant: Any token matching `_ZERO_WORDS` (`zero`, `0`, `none`, `nothing`, `không`) bound to an entity MUST trigger `count_zero` or `negation_cue` exclusion, regardless of whether the planner labeled it `ATTRIBUTE` or `ENTITY`.

#### **ATK-239-NEG-03: Privative Suffix Subsuming Number Word**
- **Concrete Input:** Prompt: `"A two-less bicycle"` or `"Formula-One-free zone"`.
- **Mechanics:** The entity name contains a number word (`Formula One`) combined with a privative suffix (`-free`) or negation cue. If the entity gate identifies `Formula One` as an admitted named entity and bypasses negation screening, the negative cue is ignored.
- **Wrong Result:** An entity in a negated or privative context is admitted for reference retrieval.
- **Stopping Invariant / Test:** Precedence Invariant: Denial cue screening (`denial_cue_spans`, `_PRIVATIVE_SUFFIXES`, `_NEGATION_STEMS`) strictly precedes and overrides any entity homograph waiver.

---

### Class 3: Identity and Binding Between Ledger Spans and Gate Tokens

#### **ATK-239-IDN-01: Entity Span Subsuming Forbidden Image Index / Deixis**
- **Concrete Input:** Prompt: `"A photo of Figure 2"` or `"The other dog"`.
- **Mechanics:** The planner model erroneously generates a single broad entity: `ENTITY("Figure 2")` or `ENTITY("The other dog")`. Under the proposed R-239 rule, the gate asks: "Is `2` or `other` bound to an entity?" Because the span of `ENTITY("Figure 2")` covers the tokens `Figure` and `2`, the gate waives numeral and deixis refusal.
- **Wrong Result:** The keyword gate emits `"figure 2"` or `"the other dog"`, passing through to the roster as `Image 1 shows Figure 2.` This directly resurrects defect F2/F-02.
- **Stopping Invariant / Test:** Non-Waivable Reference Safety Invariant: The ledger's entity classification may ONLY waive the `_NUMBER_WORDS` / `_ROMAN` denylists for approved entity categories. It must NEVER waive `_IMAGE_NOUNS`, `_INDEX_MARKERS`, or `_DEIXIS_WORDS`. Any entity span containing an image noun or deixis word must be unconditionally refused.

#### **ATK-239-IDN-02: Merged Query Boundary Bleed Across Attributes**
- **Concrete Input:** Prompt: `"A cat, third version, black."`
- **Mechanics:** Planner creates `ENTITY("cat")` and `ATTRIBUTE("third version")`. In `auto_reference_keywords.py:_query`, affirmative attributes are merged with the entity into query `"cat third version black"`. When the surface gate inspects the query tokens, token `third` is present. If the gate checks whether `third` is bound in the ledger, it sees that `third version` is an attribute of `cat`.
- **Wrong Result:** The gate assumes that because `third` is in an attached attribute, it is a valid visual descriptor, admitting an ordinal indexing phrase into retrieval.
- **Stopping Invariant / Test:** Attribute Kind Classification Invariant: Attributes containing ordinals (`first`, `second`, `third`, `thứ`, `第`) or deixis must be rejected as non-visual indexing attributes and must cause the query to be `query_unsupported`.

#### **ATK-239-IDN-03: Sub-Span Overlap on Overlapping Kinship and Count Spans**
- **Concrete Input:** Vietnamese Prompt: `"Ảnh ba con gà"` (Photo of father vs Photo of three chickens: `ảnh` = photo; `ba` = father or three).
- **Mechanics:** The word `ba` appears immediately following the image noun `ảnh` and preceding `con gà`. The planner interprets `ba` as `ENTITY("ba")` (father) and `con gà` as `ENTITY("con gà")` (chicken). However, in Vietnamese `ảnh ba` can mean "photo #3", and `ba con gà` means "three chickens".
- **Wrong Result:** The gate admits `ba con gà` as a father-chicken entity, ignoring that `ba` is in a pre-nominal count position for `gà`.
- **Stopping Invariant / Test:** Contextual Classifier Priority: If a token $T$ is syntactically adjacent to a classifier for a following noun, the classifier syntax takes absolute precedence over any preceding noun interpretation.

---

### Class 4: Ledger Trust and Planner Mistakes

#### **ATK-239-TRS-01: Planner Hallucination Omitting Count on Pre-Nominal Numeral**
- **Concrete Input:** Prompt: `"A room with three white dogs."`
- **Mechanics:** The VLM planner hallucinates and emits `ENTITY("three white dogs")` as a single un-decomposed entity, with zero `COUNT` requirements. Under the naive R-239 design, because there is no `COUNT` requirement in the ledger, the gate assumes `three` is not a count!
- **Wrong Result:** `three white dogs` is admitted as an entity keyword. A wrong reference is pulled (images indexing count 3).
- **Stopping Invariant / Test:** Deterministic Veto / Disagreement Refusal: Deterministic rules maintain an unambiguous English count grammar (`<number_word> + <optional_adjectives> + <plural_noun>`). When this pattern is detected in an entity span, but the ledger lacks a matching `COUNT` requirement, there is DISAGREEMENT. Disagreement must fail closed by refusing the keyword (`query_unsupported`).

#### **ATK-239-TRS-02: Advisory Diagnostic Bypass on Uncovered Number Tokens**
- **Concrete Input:** Complex prompt where the planner leaves the excerpt `"two"` uncovered, generating an advisory diagnostic `words_uncovered` without marking the ledger `NEEDS_REVIEW`.
- **Mechanics:** The ledger remains `COMPLETE` and `TRUSTED` because uncovered word count is below the blocking threshold. However, the token `two` is not covered by any requirement.
- **Wrong Result:** The gate attempts to look up the requirement binding for `two`, finds none, and if not strictly fail-closed, falls back to admitting the surrounding entity.
- **Stopping Invariant / Test:** Token Coverage Invariant: A number-like word may be disambiguated as non-numeric ONLY if it is strictly covered by an authoritative requirement span. Any number-like token that falls outside requirement excerpts must be treated as `NUMERAL` and refused.

#### **ATK-239-TRS-03: Schema Downgrade via VLM Simulator / Fallback Attempt**
- **Concrete Input:** Prompt processed during a provider timeout where the system falls back to a secondary planner or repair attempt.
- **Mechanics:** The fallback planner returns requirements that omit reply-local `depends_on` bindings or uses an older contract version (contract v2).
- **Wrong Result:** If dependencies are missing, the gate cannot verify whether a number word is bound as a count or an entity, leading to silent admission.
- **Stopping Invariant / Test:** Contract Version Gate: Semantic disambiguation is permitted ONLY on contract version 3 payloads where `depends_on` is explicitly verified and acyclic. On contract v2 or missing binding evidence, the gate must fall back to the strict static denylist.

---

### Class 5: Multilingual Homographs

#### **ATK-239-HOM-01: Language Confusion on Cross-Lingual Homographs (`ba`, `nam`, `hai`)**
- **Concrete Input:**
  - Vietnamese prompt: `"ba người lính"` (three soldiers).
  - English prompt: `"a soldier with a BA degree"`.
- **Mechanics:** The token `ba` is a number in Vietnamese, but an acronym/noun in English. If the prompt language is not strictly declared and bound to the ledger, an adversary submits a Vietnamese prompt containing counts (`ba người lính`) under an English declared profile, or mixes Vietnamese and English.
- **Wrong Result:** In the English profile, the gate assumes `ba` is an English word (not a count) and waives numeral refusal, admitting `"ba người lính"`.
- **Stopping Invariant / Test:** Multi-Lexicon Union Invariant: If a token exists in ANY admitted language's number list (English, Vietnamese, Spanish, German, etc.), it MUST be treated as a number by default across all profiles unless: (a) the ledger explicitly asserts the language, AND (b) the language's grammar proves non-numeric usage.

#### **ATK-239-HOM-02: Vietnamese Kinship vs Count Homograph Ambiguity (`ba` / `năm`)**
- **Concrete Input:**
  - Case A (Kinship/Entity): `"người ba"` (the father), `"ba tôi"` (my father).
  - Case B (Count): `"ba người"` (three people), `"năm con mèo"` (five cats).
  - Case C (Temporal/Entity): `"năm mới"` (new year), `"năm 2024"`.
- **Mechanics:** In Vietnamese, `ba` preceding a noun/classifier is a count ("three"); following a kinship marker or pronoun, it is a noun ("father"). In `năm`, preceding a classifier it is "five"; preceding an adjective (`mới` = new) or alone it is "year".
- **Wrong Result:** If the planner labels `"ba người"` as an entity, or fails to detect that `người` acts as a classifier in `"ba người"`, count phrases are requested.
- **Stopping Invariant / Test:** Deterministic Vietnamese Syntax Guard:
  - If `ba` or `năm` is immediately followed by a classifier (`con`, `cái`, `chiếc`, `người`, `bông`, `cây`, `quyển`, `bức`, `tấm`, etc.), it is an UNAMBIGUOUS COUNT.
  - If the ledger does not bind it as `COUNT`, the system flags disagreement and REFUSES.
  - Only when `ba` is preceded by a kinship indicator (`người ba`, `cha ba`) or `năm` is followed by an adjective (`năm mới`) may it be admitted as an entity.

#### **ATK-239-HOM-03: European Language Number / Noun Homographs (`elf`, `neuf`, `vier`)**
- **Concrete Input:** Prompt: `"a fantasy elf with a bow"` (English entity) vs German `"elf Hunde"` (German 11 dogs).
- **Mechanics:** German `elf` is 11; English `elf` is a mythical creature. French `neuf` is 9 and "new".
- **Wrong Result:** German count `elf Hunde` is submitted; gate assumes English `elf` and admits count 11.
- **Stopping Invariant / Test:** Script-family and profile isolation: German number words must only be waived if the prompt is proven non-German, and within German, pre-nominal `elf` must strictly refuse.

---

### Class 6: Failure Paths

#### **ATK-239-FLR-01: Disagreement Exception Handling Falling Back to Open Admission**
- **Concrete Input:** Planner output contains an invalid dependency target index or unexpected requirement kind, raising a validation exception during ledger lookup.
- **Mechanics:** If the disambiguation lookup catches exceptions and logs a warning while allowing execution to proceed with default entity admission.
- **Wrong Result:** Corrupted or invalid ledgers silently bypass numeral filtering and admit illegal tokens.
- **Stopping Invariant / Test:** Hard Exception Refusal: Any exception, missing dictionary entry, or unhandled token in the disambiguation pipeline must raise a blocking refusal (`query_unsupported` or `ledger_untrusted`).

#### **ATK-239-FLR-02: Partial Timeout on VLM Planning Defaulting to Raw Prompt Pass-Through**
- **Concrete Input:** The VLM planner exceeds `read_timeout_seconds` or is rate-limited; caller-enhanced planning falls back to unparsed tags.
- **Mechanics:** If caller-enhanced keywords are generated without a full trusted ledger when the planner is busy.
- **Wrong Result:** Caller keywords bypass semantic classification and enter retrieval un-cross-checked.
- **Stopping Invariant / Test:** Invariant: In `generation_retrieval.py:325`, `used_source = "caller_enhanced_untrusted"` is set and zero caller keywords are admitted whenever planning is degraded or incomplete.

#### **ATK-239-FLR-03: Cross-Segment Binding Desynchronization on Multi-Sentence Prompts**
- **Concrete Input:** Prompt: `"There are three animals. Father wears a hat."`
- **Mechanics:** Segment 1 has count `"three"`. Segment 2 has entity `"Father"`. If an ambiguous excerpt locator links `"three"` across the segment boundary to `"Father"`.
- **Wrong Result:** Contract v3 strictly prohibits cross-segment dependencies (`planner_binding_segment`). If bypassed, `three` corrupts the entity binding of `Father`.
- **Stopping Invariant / Test:** Segment Isolation Invariant: In `requirement_ledger.py:478-481`, cross-segment dependencies immediately raise `PydanticCustomError("planner_binding_segment")`, setting ledger status to `NEEDS_REVIEW` and failing closed.

---

## 3. Design Flaws in Planned R-239 Architecture

Inspection of the proposed design reveals three fundamental architectural flaws that must be resolved prior to implementation:

### **Design Flaw 1: The "Classifier Completeness" Fallacy**
- **Flaw:** The planned design states: *"deterministic rules only cross-check unambiguous count or index forms (for example ba directly before a Vietnamese classifier such as con, cai, chiec)"*.
- **Problem:** Natural languages possess vast, open-ended classifier systems. Vietnamese alone has over 100 classifiers (`pho`, `tòa`, `căn`, `mẩu`, `cuộn`, `chùm`, `nắm`, `đám`, `bầy`...). In English, measure/partitive nouns are equally varied (`head of`, `pairs of`, `slices of`, `brace of`). An allowlist of classifiers is inherently incomplete. An adversary can easily bypass the deterministic cross-check by selecting a valid but unlisted classifier (e.g. `ba pho tượng` = "three statues", where `pho` is a classifier for statues). If the planner hallucinates and misses the count, the incomplete classifier list will fail to trigger disagreement, and the count phrase will leak!
- **Remedy:** The deterministic rule must combine a core classifier lexicon with a general part-of-speech / noun proximity heuristic: ANY number word directly preceding ANY noun or classifier in an affirmative prompt segment is treated as a presumptive count, unless an explicit closed dictionary of approved proper nouns / idioms (e.g. `Henry VIII`, `Formula One`, `top hat`) matches the full multi-token span.

### **Design Flaw 2: The "Entity Absorption" Vulnerability**
- **Flaw:** Waiving the gate for any token that the ledger binds as an `ENTITY`.
- **Problem:** VLMs frequently emit coarse, multi-word entity excerpts that encompass non-entity words (e.g., `ENTITY("Figure 2 shows a dog")`, `ENTITY("The other car")`, `ENTITY("Three cats on a mat")`). If the gate simply checks whether token $T$ is within an `ENTITY` span, all non-entity words inside that broad span are automatically approved! This completely dismantles the surface gate, reopening defect F2/F-02.
- **Remedy:** Reference safety words (`_IMAGE_NOUNS`, `_INDEX_MARKERS`, `_DEIXIS_WORDS`) must be **strictly non-waivable**. Only the pure numeral/number-word list may be waived, and ONLY when the entity span matches an allowlisted named-entity structure.

### **Design Flaw 3: Absence of `INDEX` / `ORDINAL` Kind in Requirement Schema**
- **Flaw:** `RequirementKind` currently defines: `ENTITY`, `ATTRIBUTE`, `COUNT`, `IDENTITY`, `RELATION`, `EVENT`, `GLOBAL`, `NEGATIVE`. It has NO kind for ordinals or image indices (`second`, `next`, `fig 2`).
- **Problem:** When the planner encounters `"the second dog"`, it has no choice but to classify `"second"` as an `ATTRIBUTE` or include it in `ENTITY`. If R-239 treats all attributes as valid entity descriptors, image indexing tokens (`second`, `third`, `next`) will slip into merged keyword queries.
- **Remedy:** Schema 0.5 / contract v3 must either introduce `RequirementKind.INDEX` / `RequirementKind.ORDINAL` (which are unconditionally excluded from retrieval queries), or the gate must continue to refuse all ordinals and relative position words regardless of ledger binding.

---

## 4. Recommended Fail-Closed Disambiguation Invariant for R-239

To ensure robust implementation of decision 242b without risking reference safety, the following formal invariant is recommended:

> ### **R-239 Strict Homograph Disambiguation Invariant**
> A number-like or position-like token $T \in \text{NUMERAL\_WORDS} \cup \text{ROMAN} \cup \text{DEIXIS\_HOMOGRAPHS}$ is permitted to appear within a generation keyword query if and only if **ALL** of the following six conditions are met simultaneously:
>
> 1. **Cryptographic Ledger Authority:** The requirement ledger is in `COMPLETE` status with `CoverageVerdict.TRUSTED`, bound to the prompt envelope via matching SHA-256 digest, and generated under contract version 3 with explicit reply-local `depends_on` bindings.
> 2. **Exact Sub-Span Containment:** Token $T$ is strictly contained within the source span of an affirmative `RequirementKind.ENTITY` ($E$).
> 3. **Reference Safety Sanctity (Non-Waivable):** The host entity $E$ does NOT contain any token present in `_IMAGE_NOUNS`, `_INDEX_MARKERS`, or core deictic pointing words (`this`, `that`, `these`, `those`, `it`, `its`). Reference safety denylists can never be waived by ledger classification.
> 4. **Absence of Dependent Quantity Obligations:** No requirement of kind `COUNT` or quantity-bearing `ATTRIBUTE` depends on $E$ or overlaps token $T$.
> 5. **Deterministic Structural Veto:** Deterministic syntactic analysis confirms that $T$ does NOT occupy a pre-nominal counting position:
>    - In Vietnamese: $T$ is not immediately followed by any classifier or noun unless an approved post-nominal kinship construction (`người ba`, `ba tôi`) is verified.
>    - In English / European languages: $T$ is not immediately followed by a plural noun or partitive noun phrase.
> 6. **Disagreement Fail-Closed Refusal:** If deterministic analysis detects a count or index structure that contradicts the ledger, OR if the ledger status is untrusted/incomplete, OR if token $T$ is an unknown homograph, the keyword is strictly refused as `query_unsupported` or `negation_scope_unproven`.
>
> **Under no circumstances shall an unverified or ambiguous homograph fall back to permissive admission.**

---

# VERIFICATION LIMITATIONS & TRUTHFUL REPORTING

Pursuant to project working rules:
1. **Workspace Isolation:** All analysis and code inspections were performed strictly within the assigned workspace (`D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\agy-work\vocab-a23-review-g`).
2. **Tools Executed:** Inspection was conducted exclusively using read tools (`view_file`) on the exact files specified in the task brief. No command executions, network connections, web searches, subagents, or background processes were initiated.
3. **Secrets Isolation:** No paths or files within `.secrets` were accessed, inspected, or mentioned.
4. **What Was Checked:**
   - Full diff `fe1c035..9a083e1` across all changed files (`generation_keyword_gate.py`, `generation_retrieval.py`, `test_generation_keyword_gate.py`, `test_generation_retrieval_attacks.py`).
   - Implementation logic of unchanged dependencies (`generation_keywords.py`, `generation_references.py`, `auto_reference_keywords.py`, `auto_reference_safety.py`, `requirement_ledger.py`, `audit_plan.py`).
   - All 31 attack table rows, Hypothesis properties, and mutant histories.
   - Theoretical and concrete probes against all five hunting classes and six R-239 attack classes.
5. **What Could Not Be Checked (Assumptions Labeled):**
   - *Full test suite runtime execution:* Per project instructions ("run no commands unless the task says so"), delta and full pytest suites were not executed in this session; test pass status (1074 passed in task notes) is based on code audit of the committed tests and verified assertions.
   - *Live VLM inference:* The R-239 design is not yet implemented in code; all analysis of planner behavior, classifier cross-checks, and failure modes in Part B represents reasoned pre-mortem domain analysis based on the contract specifications in `requirement_ledger.py` and `audit_plan.py`. Any assumption regarding future planner performance is explicitly labeled as an architectural assumption.
