> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Single-Pass Code Review: R3-COUNT-READING Attempt 1

- **Task:** Multilingual count-numeral reading & lenient/relative count forms (decisions 298e, 299d, 295, 282, 278, 130)
- **Reviewer Family:** Independent reviewer from another model family
- **Review Method:** Single-pass review (decision 112), high-risk parser & false-pass discipline (decision 130)
- **Verdict:** **RETURN** (blocked by two P2 defects: Korean "열" code/documentation contradiction & unenforced counter constraint for Korean determiners in claims parser)

---

## 1. Findings Table

| ID | Severity | File:Line | Exact Input / Path | Observed vs Expected | Impact | Minimal Fix | Evidence |
|---|---|---|---|---|---|---|---|
| **F-01** | **P2** | [`src/image_correction/count_numerals.py:951, 991, 1024`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rev-g/src/image_correction/count_numerals.py#L951-L1028) | Requirement text containing Korean homograph `"열"` (e.g. `"열이 있는 환자"` [patient with fever] or `"앞 열"` [front row]) | **Observed:** `"열"` and particle forms (`"열이"`, `"열을"`) are read as standalone integer 10.<br>**Expected:** `"열"` is dropped or treated as ambiguous unless accompanied by a counter, matching task handoff and documentation (`tasks/R3_COUNT_READING_TASK.md:97`). | Direct conflict with documented behavior (*"Korean '열' is ambiguous and Sino-Korean and on'yomi numerals are unread"*). Non-numeric uses of "열" (heat/fever 熱, row/line 列, open 열다) spurious-read as 10, causing false count contradictions or unintended typing. | Remove `"열"` from `_KO_TENS[1]` in `_KO_STANDALONE` or require a counter before reading it as 10 (treat like `_KO_DETERMINER`), and add it to Korean ambiguous words or unread standalone forms. | `reasoned` (full path trace) |
| **F-02** | **P2** | [`src/image_correction/count_numerals.py:1134-1144`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rev-g/src/image_correction/count_numerals.py#L1134-L1144), [`src/image_correction/count_claims.py:664-668`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rev-g/src/image_correction/count_claims.py#L664-L668) | Korean claim with determiner prefix and no counter (e.g., entity `"모난 컵"`, requirement text `"세모난 컵"` [triangular cup]) | **Observed:** `numeral_prefix("ko", ...)` returns `(1, 3)` for `"세"`, and `_skip` passes `"모난 컵"` to match the entity without requiring a counter.<br>**Expected:** Determiner forms (`"한"`, `"두"`, `"세"`, `"네"`) are rejected unless immediately followed by a classifier from `KO_COUNTERS`. | Violates documented grammar constraint in `numeral_prefix` docstring (*"Korean and Japanese read no determiner form here ('han', 'du') unless a counter follows; the caller checks the counter"*). The caller (`count_claims.py`) never checks the counter because `_skip` yields `text` unconditionally. Allows false claim extraction from compound words. | In `numeral_prefix` or `_parse_chars`, verify that if a Korean determiner form matches, the remainder of the text strictly starts with one of `language.classifiers`. | `reasoned` (full path trace) |
| **F-03** | **P3** | [`src/image_correction/count_numerals.py:585, 814`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rev-g/src/image_correction/count_numerals.py#L585-L820) | English prompt with verb "seize" (e.g., `"police seize two cars"`, entity `"cars"`) | **Observed:** French reader matches `"seize"` as 16; English reader matches `"two"` as 2. Combined reading yields `values=(2, 16)`, causing `contradicts_text` -> `UNVERIFIABLE`.<br>**Expected:** English verb "seize" does not collide cross-language, similar to German "elf" and Spanish "once" which were explicitly added to `ambiguous` and dropped. | Spurious demotion of valid English prompts containing the word "seize" to `UNVERIFIABLE`. (Nonblocking per decision 112 as it fails closed rather than creating a false pass). | Add `"seize"` to French `ambiguous` or drop single-token standalone "seize" when not part of a compound French numeral run. | `reasoned` (full path trace) |
| **F-04** | **P3** | [`src/image_correction/count_claims.py:415, 499`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rev-g/src/image_correction/count_claims.py#L415-L499) | Spaced hyphen range in spaced-script languages (e.g., `"2 - 4 mugs"`) | **Observed:** Regex `_DIGIT_RANGE` contains `\s*` around the hyphen, but is executed against `words[0]` from `text.split()`, which can never contain spaces. Spaced ranges fail claim parsing and fall back to strict mode.<br>**Expected:** Either `_DIGIT_RANGE` regex reflects its tokenized usage without redundant `\s*`, or spaced ranges are handled in `_range_spaced`. | Dead regex pattern; spaced ranges fail closed to strict equality. | Remove `\s*` from `_DIGIT_RANGE` or normalize hyphen spacing before `text.split()`. | `reasoned` (code inspection) |

---

## 2. Detailed Findings Breakdown

### F-01 (P2): Documentation & Handoff vs. Implementation Conflict on Korean "열" (10)
- **File & Line:** [`src/image_correction/count_numerals.py:951, 991, 1024`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rev-g/src/image_correction/count_numerals.py#L951-L1028), [`tasks/R3_COUNT_READING_TASK.md:97`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rev-g/tasks/R3_COUNT_READING_TASK.md#L97)
- **Path & Context:**
  In `tasks/R3_COUNT_READING_TASK.md:97` under *"Problems, risks and remaining work (residuals)"*, the implementer reported:
  > *"Ambiguity costs, all demotions: ... Korean '열' is ambiguous and Sino-Korean and on'yomi numerals are unread; ..."*
  However, in `src/image_correction/count_numerals.py`:
  - Line 951: `_KO_TENS: Final = {1: "열", 2: "스물", ...}`
  - Line 991: `standalone[stem] = number` sets `_KO_STANDALONE["열"] = 10`.
  - Line 981: `_KO_PARTICLES = ("", "이", "가", "을", "를", "은", "는", "의", "만", "도", "씩", "과", "와")`.
  - Line 1024: `_ko_value(word)` matches any word ending in a particle whose stem is in `_KO_STANDALONE`.
- **Result:**
  The word `"열"` is NOT in any ambiguous set, nor is it unread. It is parsed as integer `10` standalone or with any particle (`"열이"`, `"열을"`, `"열은"`).
  In Korean, "열" is an extremely frequent non-numeric homograph:
  1. 열 (熱): heat, fever, passion.
  2. 열 (列): line, row, column, queue.
  3. 열- (열다): to open (e.g. 열어, 열린).
  Any Korean prompt mentioning fever ("열이 있는...") or a row ("첫 번째 열의...") will have `10` injected into `values`, leading to unwarranted count contradictions and demoting legitimate generations to `UNVERIFIABLE`.
- **Minimal Fix:**
  Align code with the documentation by excluding bare `"열"` from `_KO_STANDALONE` (or requiring a counter following `"열"`), and adding `"열"` to Korean ambiguous words.

---

### F-02 (P2): Unenforced Counter Constraint for Korean Determiners in `numeral_prefix` / `count_claims.py`
- **File & Line:** [`src/image_correction/count_numerals.py:1124-1145`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rev-g/src/image_correction/count_numerals.py#L1124-L1145), [`src/image_correction/count_claims.py:664-668`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rev-g/src/image_correction/count_claims.py#L664-L668)
- **Path & Context:**
  In `count_numerals.py`, the docstring for `numeral_prefix` specifies:
  > *"Korean and Japanese read no determiner form here ('han', 'du') unless a counter follows; the caller checks the counter."*
  However, in `count_numerals.py:1135`:
  ```python
  elif code == "ko":
      forms = {**_KO_STANDALONE, **_KO_DETERMINER}
  ```
  `_KO_DETERMINER` includes single-syllable determiners: `"한": 1`, `"두": 2`, `"세": 3`, `"네": 4`.
  In `count_claims.py:660-668`:
  ```python
  first = _char_numeral(code, rest)
  if first is None:
      continue
  end, value = first
  for after in _skip(rest[end:], language.classifiers):
      claims.extend(_chars_after(code, language, after, entities, entity_first, lead_kind, value))
  ```
  And `_skip(text, options)` is defined as:
  ```python
  return [text, *(text[len(item) :] for item in options if item and text.startswith(item))]
  ```
- **Result:**
  `_skip` unconditionally returns `text` as its first element. It never requires that a classifier be present.
  If a prompt contains `"세모난 컵"` (triangular cup) and the entity is `"모난 컵"`:
  `_char_numeral("ko", "세모난 컵")` matches `"세"` (`end=1, value=3`).
  `_skip("모난 컵", language.classifiers)` yields `"모난 컵"`.
  `_chars_after` matches entity `"모난 컵"` and produces `CountClaim(ClaimKind.EXACT, target=3)`.
  The determiner was accepted without any classifier/counter, directly violating the contract stated in `numeral_prefix`.
- **Minimal Fix:**
  In `_parse_chars`, if `code == "ko"` and the matched prefix is from `_KO_DETERMINER`, ensure that `rest[end:]` strictly starts with a member of `language.classifiers` (do not yield `text` without stripping a classifier).

---

### F-03 (P3): French "seize" (16) Cross-Language English Collision
- **File & Line:** [`src/image_correction/count_numerals.py:585, 814`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rev-g/src/image_correction/count_numerals.py#L585-L820)
- **Path & Context:**
  In `count_numerals.py`, the German reader explicitly drops `"elf"` (collides with English *elf*), and Spanish drops `"once"` (collides with English *once*).
  However, French `_FR_TEENS[16] = "seize"` is retained without ambiguity dropping.
  In `observation_audit.py:2365`, `_ENGLISH_NUMERAL_RUN` only matches multi-word runs of English numerals. Single-word English numerals (such as "two") are not masked.
- **Result:**
  For an English prompt `"police seize two cars"`, `read_numerals` yields `values = (2, 16)`.
  Because `values` contains multiple distinct numbers, `application_count` returns `None`, `contradicts_text` triggers, and the requirement is demoted to `RequirementStatus.UNVERIFIABLE`.
- **Minimal Fix:**
  Add `"seize"` to `ambiguous` in the French lexicon definition, dropping bare single-token "seize" unless part of a longer French phrase.

---

### F-04 (P3): Dead Regex Pattern in `_DIGIT_RANGE`
- **File & Line:** [`src/image_correction/count_claims.py:415, 499`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rev-g/src/image_correction/count_claims.py#L415-L499)
- **Path & Context:**
  `_DIGIT_RANGE` is compiled as `r"(\d+)\s*[-–—~〜]\s*(\d+)"`.
  In `_read_spaced`:
  ```python
  words = text.split()
  if words and (matched := _DIGIT_RANGE.fullmatch(words[0])) is not None:
  ```
- **Result:**
  `words[0]` is produced by `text.split()`, which splits on all whitespace. `words[0]` can never contain spaces. If a range is written as `"2 - 4 mugs"`, `words[0]` is `"2"`, which does not match `_DIGIT_RANGE`. The `\s*` in the regex is dead code.
- **Minimal Fix:**
  Remove `\s*` or preprocess spaced dashes before splitting.

---

## 3. Coverage & Verification Table

| Dimension | Evaluated Scope | Status | Evidence & Notes |
|---|---|---|---|
| **False Passes (Top Priority)** | Homographs, ambiguous words, multi-language interference | **Clean** (Fail-Closed) | Multi-reader collisions fail closed to `UNVERIFIABLE` via `contradicts_text`. Single-word collisions only demote (see F-03), never falsely pass. |
| **Lenient Claim Lifts** | `EXACT`, `AT_LEAST`, `AT_MOST`, `RANGE` in generation path | **Clean** (Verified) | Lifts strictly require: (1) `read_claim` matches whole text, (2) noun matches bound ledger `ENTITY` by ID (I3), (3) VLM reply agrees with claim form & requested number (I1), (4) `claim.admits(observed)` is True. |
| **Relative Claims** | "add N more", "remove N" | **Clean** (Verified) | Always evaluate to `UNVERIFIABLE` in `count_check_status` (residual R-REL). Wire has no source count; no false pass is possible. |
| **Edit Path Preservation** | Image editing verification requests | **Clean** (Verified) | Edit verification requests have no `depends_on` entity bindings; claims parser fails closed to strict equality. |
| **F4 Attestation** | Exact final count attestation | **Clean** (Scope-Checked) | `attested_match` and `attested_total` remain English-only closed grammar. Foreign numerals never attest F4. |
| **Unicode & Script Injection** | NFKC normalization, combining marks, fullwidth digits, Thai digits | **Clean** (Verified) | Full folding via `fold_text` and `unicodedata.normalize('NFKC', ...)`. Non-decimal and invalid script digits fail closed to `CountUnreadableError`. |
| **Grammar Correctness: vi** | Vietnamese compounds, "mốt/lăm/tư/linh/lẻ", classifiers | **Clean** (Verified) | Tone marks and special unit variants ("mốt", "lăm", "tư") modeled correctly with classifier stripping. |
| **Grammar Correctness: id** | Indonesian cardinals, "se-" prefix, "belas", "puluh" | **Clean** (Verified) | Standard Indonesian 1..999 structure verified. |
| **Grammar Correctness: ru** | Russian nominative 1..999, "один/одна", "два/две" | **Clean** (Verified) | Nominative forms correctly modeled. Oblique cases fail closed as unread. |
| **Grammar Correctness: de** | German inverted compounds ("einundzwanzig"), "elf" dropped | **Clean** (Verified) | Compounds and teens correctly inverted. Ambiguous "elf" dropped. |
| **Grammar Correctness: es, pt, it** | Romance languages, "y"/"e" conjunctions, elisions | **Clean** (Verified) | Spanish, Portuguese, and Italian compounds and elisions ("ventuno", "ventotto") handled. Articles ("un", "una", "um") dropped. |
| **Grammar Correctness: fr** | French "soixante-dix", "quatre-vingts", Belgian/Swiss forms | **Clean** (Verified) | Standard and Belgian/Swiss ("septante", "huitante", "nonante") correctly formed. |
| **Grammar Correctness: th** | Thai unspaced script, "ยี่สิบ/เอ็ด", classifier boundaries | **Clean** (Verified) | Longest prefix match with mandatory classifier boundary or end-of-text check. |
| **Grammar Correctness: ko** | Native Korean 1..99, determiners, counters | **Defect** (F-01, F-02) | See Findings F-01 (undocumented "열" read) and F-02 (determiners accepted without counter). |
| **Grammar Correctness: ja** | Native Japanese hitotsu 1..9, hitori, futari | **Clean** (Verified) | Hitotsu series and hitori/futari verified; kanji handled by Han reader. |
| **Mutant M8 Equivalence** | Surviving mutant in `count_observation.py:323` | **Clean** (Verified Equivalent) | Mathematical proof: `claim_agrees` forces `requested == bound`, so `claim.admits(observed)` strictly implies `direction is MATCH`. M8 is an equivalent mutant. |
| **Killed Mutants M1-M7, M9-M11** | Targeted mutation suite on changed lines | **Clean** (Verified) | 10 of 11 mutants killed by targeted tests. |
| **Plumbing & Entity Caps** | `count_entities` on `VerificationRequirementInput` | **Clean** (Verified) | Plumbed through `observation_verify` and `generation_acceptance`. Capped at 512 items, 4096 chars. Excluded from wire when empty. |
| **Configuration Audit Gate** | Retained literals, deployment settings | **Clean** (Verified) | All literals correctly classified as `protocol-bound` or `safety-bound`. No hidden defaults or unvalidated settings introduced. |

---

## 4. Analysis of Invariants and Mathematical Equivalence of Mutant M8

### 4.1. Mutant M8 Equivalence Proof
In `src/image_correction/count_observation.py:315-325`:
```python
if (
    claim is not None
    and claim.kind in _LENIENT_CLAIMS
    and claim_agrees(claim, observation.form, observation.requested)
):
    if observation.direction is CountDirection.MATCH and claim.admits(observation.observed):
        return answer
    return RequirementStatus.UNVERIFIABLE
```
Mutant M8 drops `observation.direction is CountDirection.MATCH`.
- In `observe_count`, `observation.direction` is computed via `compare_count(observation.form, observation.requested, observation.observed)`.
- For `ClaimKind.AT_LEAST`: `claim_agrees` requires `form == CountBound.AT_LEAST` and `requested == claim.low`. If `claim.admits(observed)` is true, then `observed >= claim.low == requested`, which means `delta = observed - requested >= 0`. Under `compare_count`, `AT_LEAST` with `delta >= 0` produces `CountDirection.MATCH`.
- For `ClaimKind.AT_MOST`: `claim_agrees` requires `form == CountBound.AT_MOST` and `requested == claim.high`. If `claim.admits(observed)` is true, then `observed <= claim.high == requested`, which means `delta = observed - requested <= 0`. Under `compare_count`, `AT_MOST` with `delta <= 0` produces `CountDirection.MATCH`.
- For `ClaimKind.RANGE`: `claim_agrees` requires either (`AT_LEAST` with `requested == claim.low`) or (`AT_MOST` with `requested == claim.high`). In both branches, `claim.admits(observed)` implies `observed` satisfies the respective half-bound, guaranteeing `CountDirection.MATCH`.
Thus, whenever `claim_agrees` and `claim.admits` hold, `observation.direction` is mathematically invariant to `CountDirection.MATCH`. Mutant M8 is genuinely equivalent. Retaining the guard in production code is sound defense-in-depth.

### 4.2. Invariant I1, I2, and I3 Enforcement
1. **I1 (Application Reads Form & Number; VLM Only Demotes):** Validated. Wire claims cannot lift the strict equality rule unless the application's own parser (`read_claim`) extracts an identical form and bound. `count_check_status` only ever demotes `SATISFIED` to `UNVERIFIABLE`; it never raises status.
2. **I2 (Independent Language Readers & Closed Grammar):** Validated. Every reader operates over closed sets. Token-overlap masking between English and foreign spaced readers prevents cross-language fragment misinterpretation.
3. **I3 (Noun Bound to Ledger Entity):** Validated. Noun phrases are strictly checked against `bound_entities` originating from ledger `depends_on` entity IDs. Unbound lenient claims fail closed to strict equality.

---

## 5. Scope Narrowing vs. Truthful Limits Evaluation

1. **Relative forms staying `unverifiable` (Residual R-REL):**
   *Verdict:* **Truthful Limit (Justified).**
   The verification wire protocol currently carries only target candidate observations, lacking the source image count. Sourcing counts from the source image would require verifier protocol changes and coordinator changes that are explicitly barred by this task's brief and handled in parallel by `R3-COUNT-REMOVE`.
2. **F4 attestation staying English-only:**
   *Verdict:* **Truthful Limit (Justified).**
   F4 attestation certifies exact counts for downstream automatic editing pipelines. Restricting to the vetted English grammar prevents unverified foreign nominal constructions from falsely asserting count certitude.
3. **Native Japanese 1-9 only:**
   *Verdict:* **Truthful Limit (Justified).**
   Sino-Japanese kana numbers (ichi, ni, san) present extreme homography with high-frequency Japanese particles and grammar morphemes (e.g., に *ni* = dative/locative particle; し *shi* = conjunction; よ *yo* = sentence particle). Restricting kana readings to the native *hitotsu* series is linguistically necessary to prevent pervasive false passes.
4. **Edit path strict rule preservation:**
   *Verdict:* **Truthful Limit (Justified).**
   Edit requests do not carry `depends_on` ledger entity bindings. Under Invariant I3, lifting without entity bindings is strictly prohibited. Keeping strict equality on the edit path prevents false passes.

---

## 6. Review Verdict & Recommendations

### Verdict: **RETURN**

The core fail-closed invariants (I1, I2, I3), mutation testing, and plumbing are well-engineered. However, the task must be returned for a targeted Attempt 2 fix due to:
1. **F-01 (P2):** Code-vs-documentation contradiction regarding Korean `"열"`, which is parsed as 10 despite being documented as unread/ambiguous, causing spurious readings on common homographs.
2. **F-02 (P2):** Korean determiner forms (`"한"`, `"두"`, `"세"`, `"네"`) are matched without enforcing the mandatory counter constraint documented in `numeral_prefix`.

### Instructions for Implementer (Attempt 2):
1. **Fix F-01:** Remove standalone `"열"` from `_KO_STANDALONE` (or require a counter for 10), and add it to ambiguous words so non-numeric homographs are ignored.
2. **Fix F-02:** In `_parse_chars`, enforce that Korean determiner prefixes require `rest[end:]` to match a classifier from `language.classifiers`.
3. **Address F-03 & F-04:** Add `"seize"` to French ambiguous words and clean up `_DIGIT_RANGE`.
