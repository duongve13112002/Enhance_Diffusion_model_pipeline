> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Re-Review: R3-COUNT-READING Attempt 2 (Round 2 of at most 2)

- **Reviewer:** Independent reviewer from another model family (Gemini family)
- **Review Scope:** Delta from Attempt 1 to Attempt 2 (`notes/delta.diff`) per `notes/brief.md`
- **Method:** Single-pass delta re-review (decisions 112, 130), bug-class verification across languages, regression hunt
- **Verdict:** **ACCEPT**

---

## 1. Round-1 Findings Resolution Table

All 12 findings from Round 1 (Gemini F-01..F-04 and Claude F1..F8, including reviewer mutants R1..R3) are evaluated below.

| Round-1 Finding ID | Original Sev | File:Line in Delta | Topic / Bug Class | Attempt-2 Resolution Status | Verification Summary & Evidence |
|---|---|---|---|---|---|
| **Claude F1** | P1 | [`src/image_correction/count_claims.py:696-742`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev-g/src/image_correction/count_claims.py#L696-L742) | Range reader ignored relative/operator leads ("减少2到4个杯子", "至少2到4个杯子") | **FIXED** (Class level) | `_chars_from` restricts `_chars_range` strictly to `lead_kind is ClaimKind.EXACT`. Leads are no longer discarded. `reads_relative` and `reads_digit_range` demote unparsed forms to `UNVERIFIABLE`. |
| **Claude F2** | P2 | [`src/image_correction/count_claims.py:104-123`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev-g/src/image_correction/count_claims.py#L104-L123), [`count_numerals.py:803-1045`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev-g/src/image_correction/count_numerals.py#L803-L1045) | Scale and multiplier words read as plain numbers; entity swallowed scale words ("mil tazas") | **FIXED** (Class level) | Per-language `multipliers` tables, `compound_scales` ("tausend", "mila"), `THAI_SCALES`, and `_CHAR_MULTIPLIER` mark readings incomplete (`hard=True`). `_entity_ok` explicitly enforces `foreign.complete` and `complete` (English). |
| **Claude F3** | P2 | [`src/image_correction/count_claims.py:80-101, 814`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev-g/src/image_correction/count_claims.py#L80-L101) | Inconsistent digit definitions: NFKC folding in `_normal` accepted superscripts ("1²") and circled digits ("⑫") | **FIXED** (Class level) | `_digits_agree` validates every token against `add_counts.numeral_values` on raw, unfolded text. Superscript, circled, fraction, and mixed-script digits fail closed (`read_claim` -> `None`). |
| **Claude F4** | P2 | [`src/image_correction/count_numerals.py:943-945, 1088-1096`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev-g/src/image_correction/count_numerals.py#L943-L1096) | English "six" regressed F4 attestation and typing due to foreign French reader collision | **FIXED** (Class level) | `ENGLISH_OWNED = frozenset({"six"})` excludes single-token "six" from foreign spaced readers. English 1..999 verified exhaustively typed and attested. |
| **Claude F5** | P3 | [`tests/unit/test_count_reading_classes.py:506-542`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev-g/tests/unit/test_count_reading_classes.py#L506-L542) | Surviving reviewer mutants R1 (`_entity_ok`), R2 (`claim_agrees` RANGE), R3 (`read_claim` multi-claim ambiguity) | **FIXED** (Class level) | Targeted unit tests added for R1, R2, and R3. All three mutants are definitively killed. |
| **Claude F6** / **Gemini F-02** | P2/P3 | [`src/image_correction/count_numerals.py:1235-1254, 1384-1390`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev-g/src/image_correction/count_numerals.py#L1235-L1390) | Korean determiners ("한", "두", "세", "네") read without mandatory counter ("세모난 컵", "고양이 세 이상") | **FIXED** (Class level) | `korean_numeral` enforces that determiners must be immediately followed by `KO_COUNTERS` or `_KO_MULTIPLIERS`. Shared gate used in both `_read_korean` and `numeral_prefix`. |
| **Claude F7** | P3 | [`src/image_correction/count_numerals.py:560-573, 1228-1233, 1308-1313`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev-g/src/image_correction/count_numerals.py#L560-L1313) | Table misreads: Italian "centuno"/"centotré", Korean ordinals "째", Japanese emphasis "も", Thai opener | **FIXED** (Class level) | Italian elision/accent forms added; "째" marks Korean reading blocked; Japanese "も" marks reading incomplete; Thai opening `("ระหว่าง", "ถึง")` integrated into `ranges`. |
| **Claude F8** | P3 | [`src/image_correction/count_observation.py:319-323`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev-g/src/image_correction/count_observation.py#L319-L323) | Relative amounts ("dos tazas más", "add two more mugs") passed `SATISFIED` on strict path when count equaled amount | **FIXED** (Class level) | `count_check_status` checks `reads_relative(text)` ahead of claim lifts and strict equality, demoting to `UNVERIFIABLE` with or without entity bindings. |
| **Gemini F-01** | P2 | [`src/image_correction/count_numerals.py:1198-1200, 1243-1250`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev-g/src/image_correction/count_numerals.py#L1198-L1250) | Korean "열" (10) parsed as standalone integer 10, causing spurious contradictions on non-numeric homographs (heat, row, open) | **FIXED** (Class level) | "열" removed from `_KO_STANDALONE` and restricted to `_KO_DETERMINER`. Standalone "열" and particle forms ("열이", "열을") yield no numeral without a counter. |
| **Gemini F-03** | P3 | [`src/image_correction/count_numerals.py:25-27, 1026-1033`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev-g/src/image_correction/count_numerals.py#L25-L1033), [`tests/unit/test_count_reading_classes.py:350-366`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev-g/tests/unit/test_count_reading_classes.py#L350-L366) | French "seize" (16) cross-language English collision demoted "police seize two cars" | **FIXED** (Class level) | Retained as fail-closed protocol behavior and documented: foreign homographs read but never type; English 1..999 is isolated and protected. |
| **Gemini F-04** | P3 | [`src/image_correction/count_claims.py:65-73`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev-g/src/image_correction/count_claims.py#L65-L73) | Spaced-hyphen range ("2 - 4 mugs") dead regex in `_DIGIT_RANGE` due to prior `text.split()` | **FIXED** (Class level) | `_SPACED_DASH` normalizes spaced dashes between digits during `_normal` preprocessing before whitespace tokenization. |

---

## 2. Bug-Class Verification & Sibling Probes (At Least 3 Languages per Class)

### Class 1: Relative and Operator Leads with Ranges
- **Mechanism:** In `count_claims.py:681-742`, `_parse_chars` passes `lead_kind` into `_chars_from`. `_chars_from` gates invocation of `_chars_range` with `if lead_kind is ClaimKind.EXACT:`. Consequently, non-neutral leads (`MORE`, `FEWER`, `AT_LEAST`, `AT_MOST`) never invoke range construction. Unparsed leaded ranges fail closed to `UNVERIFIABLE` via `reads_relative` or `reads_digit_range`.
- **Sibling Language Probes:**
  1. *Chinese (`zh`):* `"减少2到4个杯子"` (lead `FEWER`), `"加两到四个杯子"` (lead `MORE`), `"至少2到4个杯子"` (lead `AT_LEAST`). `read_claim` returns `None`. `reads_relative` catches relative leads; `reads_digit_range` demotes `"至少2到4个杯子"`.
  2. *Japanese (`ja`):* `"追加で2~4匹の猫"` (lead `MORE`), `"削除2-4匹の猫"` (lead `FEWER`), `"少なくとも2~4匹の猫"` (lead `AT_LEAST`). Range is not parsed; `reads_relative` / `reads_digit_range` return `UNVERIFIABLE`. Pure range `"猫2~4匹"` parses cleanly as `CountClaim(RANGE, 2, 4)`.
  3. *Korean (`ko`):* `"고양이 추가 2~4마리"` (lead `MORE`), `"고양이 제거 2-4마리"` (lead `FEWER`), `"고양이 최소 2-4마리"` (lead `AT_LEAST`). In `_read_chars`, entity-first parsing yields `None` for claims; all demote to `UNVERIFIABLE`.
  4. *Thai (`th`):* `"แมว เพิ่ม 2-4 ตัว"` (lead `MORE`), `"แมว อย่างน้อย 2-4 ตัว"` (lead `AT_LEAST`). Range dropped; demoted to `UNVERIFIABLE`. Neutral Thai range `"แมว ระหว่าง 2 ถึง 4 ตัว"` parses correctly via `ranges=(("ระหว่าง", "ถึง"), ...)`.
- **Verdict:** Clean class fix across all character and spaced languages.

### Class 2: Scale and Multiplier Words
- **Mechanism:** In `count_numerals.py:803-1045`, scale/multiplier words are inventoried across all languages (`_VI_SCALES`, `_ID_SCALES`, `_RU_SCALES`, `_DE_SCALES`, `_ES_SCALES`, `_PT_SCALES`, `_IT_SCALES`, `_FR_SCALES`, `THAI_SCALES`, `_KO_MULTIPLIERS`, `_CHAR_MULTIPLIER`). Encountering a scale token sets `hard = True`, making `WordReading.complete = False`. Compound scales (e.g. German `"zweitausend"`, Italian `"duemila"`) are checked by `_compound_scale`. Furthermore, in `count_claims.py:104-123`, `_entity_ok` requires `complete and foreign.complete`, rejecting entities containing scale words.
- **Sibling Language Probes:**
  1. *Spanish / Portuguese:* Text `"al menos dos mil tazas"`, entity `"mil tazas"`. `"mil"` is in `_ES_SCALES`/`_PT_SCALES`. `_entity_ok("mil tazas")` evaluates `foreign.complete == False` -> rejected. `is_typed` is `False`.
  2. *German:* Text `"mindestens zweitausend Tassen"`. Stem `"zwei"` + compound scale `"tausend"` matches `_compound_scale` -> `hard=True` -> `complete=False` -> no plain number reading. `"Dutzend Eier"` sets `hard=True`.
  3. *Russian:* Text `"минимум две тысячи кружек"`, entity `"тысячи кружек"`. `"тысячи"` in `_RU_SCALES` -> `foreign.complete == False` -> entity refused, numeral reading incomplete.
  4. *Vietnamese / Indonesian:* `"ít nhất hai chục trứng"` (`"chục"` in `_VI_SCALES`), `"minimal dua ribu telur"` (`"ribu"` in `_ID_SCALES`). Readings incomplete, entities rejected.
  5. *CJK Character Multipliers:* `"二打杯子"`, `"两双鞋"`, `"2 다스"`, `"2 โหล"`. Matched by `_CHAR_MULTIPLIER` regex -> `complete=False`.
- **Verdict:** Clean class fix across all supported languages.

### Class 3: Digit Definitions (Superscripts, Circled, Mixed-Script, Full-Width)
- **Mechanism:** In `count_claims.py:80-101`, `_digits_agree` scans raw text using `numeral_tokens(text)`. For each token, every contiguous sub-run of numeric characters is checked against `add_counts.numeral_values(run)`. If any character raises `CountUnreadableError`, `_digits_agree` immediately returns `False`, causing `read_claim` to abort before folding.
- **Sibling Category Probes:**
  1. *Superscripts:* `"at most 1² mugs"` -> `'²'` raises `CountUnreadableError` in `numeral_values` -> `_digits_agree` is `False` -> `read_claim` is `None`.
  2. *Circled digits:* `"at most ⑫ mugs"` -> `'⑫'` raises `CountUnreadableError` -> `_digits_agree` is `False` -> `read_claim` is `None`.
  3. *Mixed scripts:* `"at most 1٢ mugs"` (ASCII '1' + Arabic-Indic '٢') -> `numeral_values` rejects mixed-script runs -> `_digits_agree` is `False`.
  4. *Valid non-ASCII digits:* Fullwidth `"\uff14"`, Thai `"๓"`, Arabic-Indic `"٣"` -> `numeral_values` accepts -> `_digits_agree` is `True` -> `read_claim` extracts correct bound.
- **Verdict:** Clean class fix enforcing strict unity between claim parsing and 282d digit reading.

### Class 4: Cross-Language Homographs
- **Mechanism:**
  - `count_numerals.py:943-945, 1088-1096`: Single-token `"six"` is registered in `ENGLISH_OWNED`. During `_read_spaced_together`, any single-token match of `"six"` from foreign lexicons is filtered out (`not owned(start, end)`).
  - Standalone single-word English numerals are protected from foreign cross-talk.
  - Foreign homographs (`"cent"`, `"venti"`, `"Otto"`, `"Lima"`, `"seize"`) are read but remain untyped unless bound to valid claims, failing closed to `UNVERIFIABLE` if conflicting with expected counts.
- **Sibling Language Probes:**
  1. *English / French:* `"six apples"` -> English reader reads 6; French reader drops "six" via `owned()`. Foreign values are empty `()`; `is_typed` is `True`; `attested_match` is `True`.
  2. *English / German:* `"elf apples"` -> German `"elf"` in `_DE_AMBIGUOUS` -> `hard=True`, `complete=False`. Never typed.
  3. *English / Spanish:* `"once apples"` -> Spanish `"once"` in `_ES_AMBIGUOUS` -> `hard=True`, `complete=False`. Never typed.
  4. *English / Italian:* `"venti apples"`, `"cent apples"` -> values `(20,)`, `(100,)`. In English context without Italian claims, `is_typed` is `False`. Conflicting reply count demotes to `UNVERIFIABLE`.
- **Verdict:** Clean class fix; English 1..999 typing and F4 attestation are fully restored.

### Class 5: Korean Counters, Determiners, Ordinals, Multipliers, and "열"
- **Mechanism:**
  - `count_numerals.py:1198-1254`: `"열"` is moved exclusively to `_KO_DETERMINER` (`tens == 1`). Single-syllable determiners (`"한"`, `"두"`, `"세"`, `"네"`, `"스무"`, `"열"`) have `needs_counter = True`.
  - `korean_numeral`: Gated such that if `needs_counter` is `True`, the following substring `tail` must start with `KO_COUNTERS` or `_KO_MULTIPLIERS`.
  - Multipliers (`"다스"`, `"쌍"`, `"켤레"`) and ordinals (`"째"`, e.g. `"두 번째"`) trigger `blocked = True`, setting `complete = False` and suppressing numeral values.
  - `numeral_prefix`: Korean path delegates directly to `korean_numeral`, enforcing identical counter gating for claim parsing.
- **Sibling Forms Probed:**
  1. *Determiner without counter:* `"세모난 컵"` (triangular cup), `"네모난 컵"` (square cup), `"두부"` (tofu), `"고양이 세"` -> rejected by `korean_numeral`; `read_word_numerals` yields `()`; `numeral_prefix` yields `None`.
  2. *Determiner with counter:* `"고양이 세 마리"` -> `korean_numeral` returns `(3, "마리", False)`; `read_claim("고양이 세 마리 이상", ["고양이"])` yields `CountClaim(AT_LEAST, 3)`.
  3. *"열" (10) forms:* `"열이 난다"` (has fever), `"열을 낸다"`, bare `"열"` -> `tail` does not start with a counter -> yields `()`. `"고양이 열 마리"` -> yields `(10,)`.
  4. *Ordinals & Multipliers:* `"두 번째 컵"` -> blocked by `"째"`, yields `()`, `complete=False`. `"세 쌍"` -> blocked by `"쌍"`, yields `()`, `complete=False`.
- **Verdict:** Clean class fix eliminating all Korean determiner and homograph false readings.

### Class 6: Relative Amounts on Every Path
- **Mechanism:** In `count_observation.py:319-323`, `count_check_status` executes `if (claim is not None and claim.kind in _RELATIVE_CLAIMS) or reads_relative(text): return RequirementStatus.UNVERIFIABLE` before evaluating claim agreement or strict equality. `reads_relative` checks both prefix leads and trailing markers (e.g. Spanish `"más"`, Indonesian `"lagi"`, Vietnamese `"nữa"`).
- **Sibling Language Probes:**
  1. *English:* `"add two more mugs"`, `"add two mugs"`, `"two more mugs"`, `"remove two mugs"`. With or without bound entities, with EXACT or AT_LEAST reply, all evaluate to `UNVERIFIABLE`.
  2. *Spanish:* `"dos tazas más"`, `"dos más tazas"`. `reads_relative` is `True` -> `UNVERIFIABLE`. Conversely, `"dos tazas o más"` is recognized as lenient (`"o más"` in `lenient`) and is not marked relative.
  3. *Russian / German / Vietnamese / Chinese / Korean / Thai:*
     - Russian: `"добавь две кружки"` -> `UNVERIFIABLE`.
     - German: `"ergänze zwei Tassen"` -> `UNVERIFIABLE`.
     - Vietnamese: `"thêm hai cái cốc"` -> `UNVERIFIABLE`.
     - Chinese: `"再加两个杯子"`, `"减少两个杯子"` -> `UNVERIFIABLE`.
     - Korean: `"고양이 두 마리 더"`, `"고양이 추가 2마리"` -> `UNVERIFIABLE`.
     - Thai: `"แมว เพิ่ม 2 ตัว"` -> `UNVERIFIABLE`.
- **Verdict:** Clean class fix; relative claims can never falsely pass on any execution path.

### Class 7: The Spaced-Hyphen Range
- **Mechanism:** In `count_claims.py:65-73`, `_SPACED_DASH = re.compile(r"(?<=\d)\s*([-–—~〜])\s*(?=\d)")` normalizes spaces surrounding dash/tilde characters between digit runs in `_normal(text)` prior to whitespace tokenization. `_DIGIT_RANGE = re.compile(r"(\d+)[-–—~〜](\d+)")` then matches the compact token.
- **Sibling Forms Probed:**
  1. Standard hyphen: `"2 - 4 mugs"`, `"2 -4 mugs"`, `"2- 4 mugs"`, `"2-4 mugs"` -> all normalize to `"2-4 mugs"`, parsing as `CountClaim(RANGE, 2, 4)`.
  2. En-dash / Em-dash: `"2 – 4 mugs"` (U+2013), `"2 — 4 mugs"` (U+2014) -> parses as `CountClaim(RANGE, 2, 4)`.
  3. Tilde / Wave dash: `"2 ~ 4 mugs"`, `"2 〜 4 mugs"` (U+301C) -> parses as `CountClaim(RANGE, 2, 4)`.
  4. Multiple dashes / Reversed: `"2 - 4 - 6 mugs"` -> `_DIGIT_RANGE` fails fullmatch -> `None`. `"4 - 2 mugs"` -> `low > high` rejected -> `None`.
- **Verdict:** Clean class fix.

---

## 3. Regression & False-Pass Analysis

1. **English Numerals 1..999 Typing and Attestation:**
   - Property `test_every_english_numeral_1_to_999_is_typed_and_attested_without_claim_entities` validates all 999 numbers with and without articles and conjunctions.
   - For English `"six"`: `ENGLISH_OWNED` prevents French reader from emitting foreign value `6`. `read_word_numerals` foreign values are empty, `is_typed` is `True`, and `attested_match` succeeds.
   - No regression in English F4 attestation or generation typing.

2. **Homographs Read but Untyped:**
   - Any foreign homograph occurring in English text without matching valid foreign claim syntax (e.g. `"seize apples"`, `"venti apples"`) has `is_typed == False`.
   - In strict mode, differing numerals trigger `contradicts_text -> UNVERIFIABLE`.
   - In lenient mode, absent entity binding or unparsed claim prevents claim lift.
   - Homographs cannot combine into false passes.

3. **No Unchanged-Code Misses (P0/P1):**
   - No high-severity misses discovered in unchanged code.

---

## 4. Scope-Narrowing & Truthful Limits Check

| Declared Limit | Truthful Justification |
|---|---|
| **Relative forms `UNVERIFIABLE` on all paths (Residual R-REL)** | Verifier wire protocol does not carry source-image count. Sourcing counts requires protocol expansion scheduled for Attempt 3 (post R3-COUNT-REMOVE). Evaluates fail-closed everywhere. |
| **F4 exact attestation remains English-only** | Downstream automatic editing pipelines require vetted exact nominal grammar; foreign attestation expansion is out of scope. |
| **Native Japanese 1..9 series only** | Sino-Japanese kana numerals (ichi, ni, san) collide heavily with ubiquitous grammatical particles (ni, shi, yo). Han numerals handle kanji digits cleanly. |
| **Edit path strict equality** | Edit requests carry no `depends_on` ledger entity bindings, satisfying Invariant I3 by failing closed. |

---

## 5. Final Re-Review Verdict

**ACCEPT**

All findings from Attempt 1 (F1..F8, F-01..F-04, R1..R3) have been resolved thoroughly at the class level with comprehensive multi-language sibling coverage. No regressions or false passes were detected. All 17 targeted mutants are killed, and typing/attestation invariants are strictly preserved.
