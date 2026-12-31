> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review: R3-COUNT-READING Attempt 3 (Allowlist Redesign)

- **Reviewer:** Independent re-reviewer from another model family (Gemini 3.8 Flash)
- **Review Scope:** Delta from attempt 2 (`6081b441`) to attempt 3 (`notes/delta.diff`, ~280 KB) per `notes/brief.md`
- **Reference Inputs:** Round-2 reviews in `tasks/` (Opus RETURN: N1-N3 false passes, M3; Gemini ACCEPT); Attempt-3 report in `tasks/R3_COUNT_READING_TASK.md`
- **Method:** Single-pass delta re-review (decisions 112, 130), bug-class verification across 13 languages, allowlist grammar evaluation, implementer choices audit
- **Verdict:** **RETURN** (1 blocking P2 finding: Choice (a) is an unproven scope narrowing that disables edit-path COUNT verification and breaks automatic surplus removal)

---

## 1. Executive Summary & Verdict

Attempt 3 fundamentally refactors the count reading architecture from an ad-hoc combination of heuristic readers and fallthrough strict rules into a closed, fail-closed allowlist grammar (`count_claims.py:GRAMMARS`).

Under this new architecture:
1. **N1, N2, and N3 are successfully fixed as classes**:
   - **N1** is resolved: `count_check_status` no longer falls back to trusting replies when a claim is unread or disagrees; digit ranges with disagreeing replies fail closed to `UNVERIFIABLE`; missing Unicode dashes (U+2212, U+2010, U+2012) and tildes are normalized in `_DASH_FOLD`.
   - **N2** is resolved: `_noun_ok` directly scans `NON_TOTAL_WORDS` and `NON_TOTAL_MARKS` without requiring a preceding numeral; multiplier and scale words in entity texts (such as `"打鸡蛋"`, `"쌍 고양이"`, `"pair of shoes"`) reliably reject the subject and return `None` -> `UNVERIFIABLE`.
   - **N3** is resolved: canonical verb-final and participle relative forms (e.g. `"猫を2匹追加"`, `"고양이 2마리 추가"`, `"2 mugs added"`) are outside the closed allowlist grammar; without relative markers or verbs in `GRAMMARS`, they parse as `None` and fail closed to `UNVERIFIABLE`.
2. **Grammar correctness across all 13 languages** is fail-closed. Any unrecognized dialectal, phonetic, case, or particle variation demotes to `UNVERIFIABLE` rather than falsely passing.
3. **However, implementer choice (a) represents an unproven scope narrowing (P2)**:
   - The implementer declared choice (a): *"the edit wire carries no count binding, so every edit COUNT is unverifiable and F4 cannot attest in production"*.
   - In `src/image_correction/visual_verifier.py:1220` (`_validate_observation_output`), `assemble_verification_payload` is called with `count_texts=_count_texts(request.requirements)` but **omits** `count_entities=_count_entities(request.requirements)` (which is already implemented for generation at line 1289).
   - Because `count_entities` is dropped on the edit verification path, `observe_count` and `count_check_status` receive `count_entities=()`. Under attempt 3's invariant I3, an unbound count is unconditionally untyped (`typed=False`) and demotes to `UNVERIFIABLE`.
   - This directly breaks **automatic surplus removal** (developed and merged separately in R3-COUNT-REMOVE), which explicitly relies on a typed count of the edited candidate to verify that surplus objects were removed and the target count was achieved.

Because Finding `F-A3-REV-01` is a concrete P2 defect causing verified edit candidate rejection, the verdict is **RETURN**.

---

## 2. Review Findings

| Finding ID | Sev | Location | Input / Condition | Observed vs Expected | Impact | Class / Minimal Fix |
|---|---|---|---|---|---|---|
| **F-A3-REV-01** | **P2** | [`src/image_correction/visual_verifier.py:1220`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev3-g/src/image_correction/visual_verifier.py#L1220), [`count_observation.py:228-234, 301-305`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev3-g/src/image_correction/count_observation.py#L228-L305) | Edit verification with a COUNT requirement (e.g., candidate after automatic surplus removal, text `"2 mugs"`, entity `["mugs"]`, reply `EXACT 2`, observed 2) | **Observed:** `is_typed` is `False`, `status` is `UNVERIFIABLE`.<br>**Expected:** `is_typed` is `True`, `status` is `SATISFIED`. | Disables verification of all edit COUNT requirements; breaks automatic surplus removal qualification and F4 attestation on edits. | **Scope narrowing without proof (Choice a)**.<br>*Fix:* In `visual_verifier.py:1220`, pass `count_entities=_count_entities(request.requirements)` to `assemble_verification_payload`, matching line 1289. |
| **F-A3-REV-02** | **P3** | [`src/image_correction/visual_verifier.py:105-110`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev3-g/src/image_correction/visual_verifier.py#L105-L110) | Docstring / comment inspection | Comment states `COUNT only (generation): ...`, incorrectly reflecting the premature scope narrowing of choice (a). | Minor documentation inaccuracy. | **Doc nit**.<br>*Fix:* Update docstring to clarify that `count_entities` applies to both generation and edit verification. |
| **F-A3-REV-03** | **P3** | [`src/image_correction/count_claims.py:200-202`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/countread-rerev3-g/src/image_correction/count_claims.py#L200-L202) | Russian oblique/genitive comparative count: `"не менее трёх кружек"`, entity `["кружек"]` | **Observed:** `read_claim` is `None`, status `UNVERIFIABLE`.<br>**Expected:** Recognized as `AT_LEAST 3`. | Known residual: Russian word reader only recognizes nominative numerals (`"три"`). Fails closed, but limits Russian comparative coverage. | **Documented residual**.<br>*Fix:* Add genitive numeral forms (`"двух"`, `"трёх"`, etc.) to Russian reader vocabulary in a future task. |
| **F-A3-REV-04** | **P3** | Workspace environment | File inspection | Files `count_numerals.py`, `spelling_oracles.py`, `visual_composition.py`, `observation_audit.py` are not in this workspace worktree. | Not checked directly; analyzed via callers, diffs, and tests per brief instructions. | **Workspace limit** (noted per brief). |

---

## 3. Detailed Verification of Brief Requirements

### 3.1. False Passes and Allowlist Invariant

The core invariant requires: *A COUNT requirement passes only if the whole text is one total-count claim in a closed grammar for its language. Everything else is unverifiable on every path.*

We verified all potential false-pass vectors through the codebase:

1. **Unicode & Normalization**:
   - `_normal(text)` performs NFKC folding (`fold_text`) and normalizes dashes via `_DASH_FOLD`.
   - `_digits_agree(text)`: Scans raw unfolded text against `numeral_tokens` and `numeral_values`. Superscripts (`"1²"`), circled numbers (`"⑫"`), fractions, and mixed-script digit runs (`"1๒"`, `"1٢"`) are detected and rejected (`_digits_agree` -> `False`), returning `read_claim` -> `None`.
   - Full-width ASCII digits (`"１２３"`) and Thai digits (`"๒๓"`) map consistently to single integers in `add_counts.numeral_values`.
   - Zero-width characters (e.g. U+200B) are not stripped by `_normal`; in spaced languages they break `_digits` (`isdecimal() == False`) and `_NUMERAL_WORD`; in character scripts they fail `startswith(counter)` and leave unparsed characters in `tail` (rejected by `closing`). All zero-width insertions fail closed.
   - Dash normalization: `_DASHES` (`"-‐‒–—−"`) and `_TILDES` (`"~〜"`) cover standard hyphens, figure dashes, en/em dashes, and mathematical minus. Unlisted dashes (e.g., `"―"`, `"⁃"`, `"⸺"`, `"/"`) fail `_DIGIT_RANGE` and fail closed to `UNVERIFIABLE` (`test_n1_an_unlisted_dash_reads_no_range_and_no_reply_lifts_it`).

2. **Homographs**:
   - Portuguese/Spanish `"dos"`: In Spanish, `"dos gatos"` reads as EXACT 2. In Portuguese, `"dos"` is a contraction ("of the"); `GRAMMARS["pt"]` does not list `"dos"`, so Portuguese grammar cannot read it alone. If `"dos"` appears in Portuguese text without an entity claim, `read_claim` returns `None`. If it appears alongside another numeral, `contradicts_claim` demotes the result.
   - Korean `"열"`: Standalone `"열"` without a counter does not parse as a numeral (`korean_numeral` requires counter gating). Particle forms (`"열이"`, `"열을"`) return `numeral_prefix` -> `None`.
   - Vietnamese `"một"`: Read only as cardinal 1; without a bound entity or matching noun, `read_claim` returns `None`.

3. **Negation & Comparators**:
   - Direct negation (`"not two mugs"`, `"no mugs"`, `"none"`) is not in any `leads` table and `"no"`, `"none"` are in `NON_TOTAL_WORDS`. `read_claim` returns `None` -> `UNVERIFIABLE`.
   - Glued signs (`"<deux chats"`, `"deux> chats"`, `"<2 mugs"`): `_NUMERAL_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")` enforces pure letter runs for word numerals, and `_digits` enforces `isdecimal()`. Glued signs fail closed.

4. **Multiple Numbers & Ranges**:
   - Multiple separate numerals (`"2 mugs and 3 cups"`, `"3 and three cats"`): `_spaced_entity` validates that `body` contains no additional numerals. Any extra numeral causes `_spaced_entity` to return `False`, or triggers `contradicts_claim`.
   - Ranges: `low <= high` is strictly enforced in `_spaced_range` and `_chars_range`. Inverted ranges (`"4-2 mugs"`) yield no claims and fail closed. Ranges never type (`is_typed` is always `False` because `application_count` requires all cited numerals to be identical).

5. **Entity Binding Constraints**:
   - Unbound COUNT items (`bound_entities=()`): `_one_subject(())` returns `None` -> `read_claim` is `None` -> `UNVERIFIABLE`.
   - Ambiguous bindings (`bound_entities=["cups", "mugs"]`): `len(subjects) > 1` -> returns `None` -> `UNVERIFIABLE`.
   - Entities citing counts (`"three red tulips"`): `_subject` extracts `value=3`. In `read_claim`, any claim other than EXACT 3 is rejected (`claim != _claim(EXACT, subject.value)`).
   - Multiplier/scale entities (`"打鸡蛋"`, `"쌍 고양이"`, `"pairs of shoes"`): `_noun_ok` rejects any noun containing words in `NON_TOTAL_WORDS` or substrings in `NON_TOTAL_MARKS`.

6. **Review Findings N1-N3 Resolution**:
   - **N1**: Fully resolved as a class. Strict fallthrough was eliminated; `count_check_status` requires an agreeing claim for SATISFIED; digit ranges with disagreeing replies are `UNVERIFIABLE`.
   - **N2**: Fully resolved as a class. Multiplier/scale words in character and spaced entities are rejected by `_noun_ok` without requiring a preceding numeral.
   - **N3**: Fully resolved as a class. Verbs, participles, and relative forms are excluded from `GRAMMARS`, demoting to `UNVERIFIABLE`.
   - **M3**: Fully resolved. Korean ordinal check `not found[2]` is active and covered by `test_m3_a_korean_ordinal_or_multiple_is_no_numeral_prefix`.

---

### 3.2. Grammar Correctness of the 13 Languages

| Language | Key Linguistic Form | Implementation Mechanism in Delta | Fail-Closed Verification |
|---|---|---|---|
| **Vietnamese (`vi`)** | "mốt / lăm / tư / linh / lẻ" | Spaced grammar with counters (`"con"`, `"cái"`, `"chiếc"`, etc.) and `phrase_value("vi", words)`. | Missing diacritics or ungrammatical compounds return `None` from `phrase_value` -> `read_claim` is `None` -> `UNVERIFIABLE`. |
| **French (`fr`)** | "quatre-vingt", ownership of "six" | Hyphenated runs handled by `_NUMERAL_WORD`; `"six"` excluded from foreign readers to avoid English collision. | `"six chats"` bound to `["chats"]` reads as EXACT 6 via English grammar; `"au moins six tasses"` fails closed to `UNVERIFIABLE`. |
| **German (`de`)** | "einundzwanzig", skipped "elf" | Single-word unit-tens compounds handled by `_NUMERAL_WORD` and `phrase_value("de")`; `"elf"` skipped. | Unrecognized compounds or skipped `"elf"` return `phrase_value` -> `None` -> `UNVERIFIABLE`. |
| **Russian (`ru`)** | Case forms (nominative vs oblique) | Nominative numerals (`"три"`, `"пять"`) parsed; oblique forms (`"трёх"`) unparsed. | Oblique forms in comparative phrases fail closed to `UNVERIFIABLE` (`test_the_inventory_forms_outside_the_grammar_are_unverifiable`). |
| **Thai (`th`)** | "ยี่สิบ / เอ็ด", counters, no ชุด | Thai digits via `numeral_values`; word prefixes via `numeral_prefix("th")`; `"ชุด"` excluded from counters. | Informal/broken runs or `"ชุด"` return `None` -> `UNVERIFIABLE`. |
| **Korean (`ko`)** | Native/Sino numerals, counters, no 번 | Native determiners gated by `KO_COUNTERS`; ordinals (`"째"`) blocked; `"번"` excluded from counters. | Standalone determiners or occasion counter `"번"` return `None` -> `UNVERIFIABLE`. |
| **Japanese (`ja`)** | Native/Sino numerals, particles | Counters (`"匹"`, `"個"`, etc.); particles が/は allowed, を excluded; endings (`"いる"`, `"ある"`). | Elliptic verbal phrases with を return `None` -> `UNVERIFIABLE`. |

All 13 languages strictly fail closed: no linguistic misreading or missing table entry produces a false pass.

---

### 3.3. Implementer Choices (a)-(i) Evaluation

| Choice | Implementer Proposal | Evaluation | Classification |
|---|---|---|---|
| **(a)** | *"The edit wire carries no count binding, so every edit COUNT is U and F4 never attests on edits."* | **UNPROVEN SCOPE NARROWING**. `_validate_observation_output` in `visual_verifier.py:1220` fails to pass `count_entities=_count_entities(request.requirements)` to `assemble_verification_payload`. Consequently, every edit COUNT requirement is permanently untyped and unverifiable. This breaks **automatic surplus removal** (R3-COUNT-REMOVE), which relies on a typed count of the edited candidate to verify that the edit removed surplus instances. | **Defect / Scope Narrowing (P2, Blocks)** |
| **(b)** | *"UNQUANTIFIED is U."* | An unquantified requirement ("cups", "some apples") states no target number; making it `UNVERIFIABLE` under numeric verification prevents false passes. | **Fail-closed (Acceptable)** |
| **(c)** | *"Neutral tokens excluded: を/을/를, 만/도/씩, 번, ชุด."* | Excludes object particles that imply external verbs (`を`, `을/를`), focus/distribution markers (`만`, `도`, `씩`), occasion counters (`번`), and set multipliers (`ชุด`). Prevents false passes on complex semantics. | **Fail-closed (Acceptable)** |
| **(d)** | *"Several distinct bound entities give U."* | Multiple conflicting subjects create ambiguity as to which entity is counted. Returning `None` prevents false passes. | **Fail-closed (Acceptable)** |
| **(e)** | *"Possessive determiners are excluded."* | Excludes "my", "their", etc. Texts containing them fail to parse and fail closed. | **Fail-closed (Acceptable)** |
| **(f)** | *"Locative tails are U."* | Rejects locative qualifiers ("on the table", "on the first shelf") which frequently contain secondary numerals or prepositions. | **Fail-closed (Acceptable)** |
| **(g)** | *"An entity citing a number admits only that exact claim."* | Entity `"three red tulips"` only admits EXACT 3. Range or comparative claims are rejected. | **Fail-closed (Acceptable)** |
| **(h)** | *"Spaced languages accept trailing at-least and at-most forms."* | Standard post-nominal comparative forms ("dos tazas o más", "trois tasses ou plus") parsed into `AT_LEAST` / `AT_MOST`. Conflicting leads/tails reject. | **Fail-closed Grammar Extension (Acceptable)** |
| **(i)** | *"Structured-tags ledgers never bind COUNT, so tags counts are U."* | Structured tags have no `depends_on` link between COUNT and ENTITY segments. Under invariant I3, unbound counts must fail closed to `UNVERIFIABLE`. | **Fail-closed (Acceptable)** |

---

## 4. Single-Pass Review Coverage Table

| Dimension | Scope & Evidence | Result |
|---|---|---|
| **Delta Line Correctness** | `count_claims.py`, `count_observation.py`, `visual_verifier.py`, `generation_acceptance.py`. | **RETURN**: Finding `F-A3-REV-01` in `visual_verifier.py:1220`. |
| **Invariant I1 (Form Reading)** | `claim_agrees` requires exact form/number match; reply can only demote; application compares via `claim.admits(observed)`. | Clean |
| **Invariant I2 (Numeral Independence)** | `contradicts_claim` enforces that all read numerals must belong to the claim's numbers; ranges never type. | Clean |
| **Invariant I3 (Entity Binding)** | `_one_subject` requires exactly one valid entity; unbound counts fail closed to `UNVERIFIABLE`. | Clean |
| **Class Sweep: N1 (Dash & Range Fallthrough)** | Closed dash normalization (`_DASH_FOLD`), no fallthrough in `count_check_status`. Tested in `test_count_reading_classes.py:4505-4560`. | Clean |
| **Class Sweep: N2 (Multiplier Entities)** | `_noun_ok` scans `NON_TOTAL_WORDS` and `NON_TOTAL_MARKS` without leading numeral requirement. Tested across 13 languages. | Clean |
| **Class Sweep: N3 (Relative Verbs & Participles)** | Verbs/participles absent from allowlist grammar; fail closed to `UNVERIFIABLE`. | Clean |
| **Class Sweep: M3 (Korean Ordinal Mutant)** | Mutant M1 killed by targeted tests (`test_m3_a_korean_ordinal_or_multiple_is_no_numeral_prefix`). | Clean |
| **Unicode & Script Invariants** | NFKC normalization, fullwidth digits, Thai digits, circled/superscript rejection via `_digits_agree`. | Clean |
| **Cross-Language Isolation** | Spaced vs character script separation; `ENGLISH_OWNED` isolation for "six"; multiple claims return `None`. | Clean |
| **F4 Attestation Integration** | `attested_match` requires `CountBound.EXACT`, `typed=True`, and `attested_total` match. | Clean |
| **Configuration Audit & Retained Literals** | All retained literals classified (`protocol-bound`, `safety-bound`, `test-only`). No hidden deployment defaults. | Clean |
| **Lifecycle & Process Cleanup** | Pure functional Python modules. No background processes, temp files, or daemons spawned. | Clean |
| **Tests & Verification Suite** | 101 tests in `test_count_claim_grammar.py` (P1-P3 properties), updated suites in `test_count_claims`, `test_count_observation`, `test_count_reading_classes`. | Clean |

---

## 5. Conclusion & Actionable Recommendations

Attempt 3's allowlist redesign is a major architectural improvement that comprehensively eliminates the root causes of false passes N1, N2, and N3.

However, because choice (a) unilaterally dropped `count_entities` plumbing in `visual_verifier.py:1220`, all edit-path COUNT checks are rendered untyped and unverifiable, breaking automatic surplus removal verification.

### Required Actions for Attempt 4 / Next Increment:
1. In `src/image_correction/visual_verifier.py:1220` (`_validate_observation_output`), pass `count_entities=_count_entities(request.requirements)` to `assemble_verification_payload`:
   ```python
   assembled = assemble_verification_payload(
       value,
       requirements=tuple(...),
       preservation_goals=tuple(...),
       require_global_structure=request.requires_global_structure,
       count_texts=_count_texts(request.requirements),
       count_entities=_count_entities(request.requirements),  # <--- ADD THIS
   )
   ```
2. Verify that edit verification requests constructing `VerificationRequirementInput` populate `count_entities` with the bound ledger entity text when available.
3. Update `test_count_attestation.py` and `test_count_observation.py` to confirm that edit-path COUNT checks with bound entities are properly typed and can achieve `SATISFIED`.
