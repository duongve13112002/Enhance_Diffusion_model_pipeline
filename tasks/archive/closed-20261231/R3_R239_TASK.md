> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-R239: number-word sense from the trusted ledger (decisions 240c, 242b)

## Task brief

- **Task name:** R3-R239 attempt 1.
- **Responsible role:** Developer.
- **Task difficulty and assigned model:** hard, high-risk (a wrong admission pulls wrong references); Claude Code CLI worker, Opus 5.5 (`claude-opus-5-5`), effort high (set by the PM brief).
- **Preloaded skills:** none (template formats followed).
- **Objective:** replace the blanket refusal of number words in the generation keyword gate with sense disambiguation. The sense comes from the trusted VLM requirement ledger the planner already produces (no extra call). Deterministic rules only cross-check count and index forms. Disagreement, an untrusted ledger or an unknown sense refuses (R-239).
- **Scope:** `generation_keyword_gate.py`, `generation_keywords.py`, `generation_retrieval.py`, `generation_references.py`, new `tests/unit/test_generation_number_sense.py`. The correction path (`auto_reference_*`, `reviewed_ledger.py`) is unchanged.
- **Binding PM triage:** pre-mortem flaws 2 and 3 accepted (image nouns, index markers, deixis, ordinals and position words are never waivable; no new schema kind). Flaw 1 accepted in principle: the ledger structure is the primary signal, and the veto has no closed classifier list.

### Research required before code

1. How does the ledger represent entities, counts, attributes and spans? (`audit_plan.py`, `requirement_ledger.py`)
2. How does the keyword query map to prompt spans? (`auto_reference_keywords._query`)
3. How do the gate's four tokenization views relate to raw offsets? (`generation_keyword_gate._tokens`, `_views`)
4. Where does the roster subject come from, and where is it gated? (`reference_prompt_compiler.reference_subject`, `generation_references.allocate_generation_references`)

### Configuration impact

None. The change is safety-bound logic with no deployment or user choice. The new literals (cardinal and ordinal split, name closers, minimum head length, kinship followers, container kinds, payload version) are classified in the audit below. No setting, schema or profile changes. `generation_pipeline.retrieval.max_keyword_characters` and `keyword_scripts` are read exactly as before.

## Completion report

### Fail-closed allowlist invariant (also in both module docstrings)

The numeral refusal of one token occurrence in a generation keyword is lifted only when ALL of these hold. Otherwise the gate refuses as before (`query_unsupported`), and denial rules always run first.

1. **Kind:** the token is a cardinal number word (any listed language) or a Roman numeral. Never waived: image nouns, index markers, deixis or position words, ordinals (`first`, `second`, `thứ`, `nhì`, ...), zero words and numeral characters (digits, `Ⅷ`, CJK numerals). (`_waivable_number`)
2. **Provenance:** the ledger is COMPLETE and TRUSTED, and it is bound to the prompt digest (checked again inside `number_waiver`). Every requirement is user-typed (STRUCTURED), or the planner reply is payload v3. (`_sense_provenance`, keywords)
3. **Binding:** the token is found at the same offsets when the gate tokenizes the whole prompt segment, so a token made by a slice or by boundary bleed never matches. It lies inside the keyword's own affirmative ENTITY span. Every requirement overlapping it is an ENTITY, RELATION or EVENT outside the negative scope, and this ENTITY is the only one. A COUNT, ATTRIBUTE, NEGATIVE, IDENTITY or GLOBAL requirement overlapping the token refuses. A COUNT that depends on the ENTITY refuses. (`number_waiver`, keywords)
4. **Deterministic veto agrees** (`number_in_name_position`, gate), read on the authoritative prompt. Two shapes are allowed, and both need:
   - Neither the token nor the ENTITY span cuts a word.
   - No image noun, weak noun, index marker or index head noun (a2 F2: `Index`, `Take`, `Step`, `ví dụ`, `số`, ...) lies within 2 words either side.

   **Name form** (N):
   - N1. After the token come only spaces, then the end of the segment or one of `, . ; : ! ? ) ] } " ” »`. **Any other following word vetoes** (unless the kinship form holds): an unlisted classifier (`pho`), a plural, a partitive or an adjective. This is the counting position, and it needs no classifier list.
   - N2. Before the token come spaces, then a plain head word of at least 2 letters inside the ENTITY. The head is not a number, ordinal, image noun, weak noun, index marker or deixis word.
   - N3. The token starts upper case (a Roman numeral is all upper case), and its segment holds a lower-case letter.

   **Kinship form** (K; added by the PM triage of attempt 1 for `ba` = father; `_kinship_form`, gate):
   - K1. The token is the kinship noun `ba` (father; `_KINSHIP_NOUNS`, a2). Every other cardinal before a pronoun (`năm con`, `hai em`, `mười họ`) is a count, and no other language has a kinship form.
   - K2. After the token come spaces only, an optional `của`, then exactly one closed Vietnamese personal or possessive pronoun (`_KINSHIP_FOLLOWERS`: `tôi tao mình em anh chị con cháu nó họ`, `chúng tôi`, `chúng ta`, `chúng mình`). The pronoun is matched on its exact accented form (NFC and case-folded; no unaccented folding). The whole chain lies inside the ENTITY span, and then only a clause end as in N1 (without `:`, `_KINSHIP_CLOSERS`, a2) may follow. Any other word before or after the pronoun vetoes, since `con` is also a classifier (`ba con mèo`).
   - K3. A word before the token inside the ENTITY span must be a plain word (as in N2).
   - `nó` is listed, but its skeleton `no` is an English denial cue, so `ba nó` is still excluded earlier (and `nó` is deixis).
5. **Query and subject:** the normalized query and the roster subject (the same ENTITY text) lift a skeleton only if every occurrence of it was proven, in the separate spans and in the merged spans the query is built from (a2 F3; a1 proved the separate spans only). `GenerationKeyword.waived_numbers` carries that skeleton set to allocation.

The admitted shapes are therefore "Name Number" at the end of a clause (`Henry VIII`, `Louis XIV`, `Formula One`, `anh Ba`, `chị Hai`, `ông Năm`, `Rue Neuf`) and Vietnamese kinship at the end of a clause (`ba tôi`, `ba của em`, `ba con`, `Ba của chúng tôi`, `người ba tôi`). No closed name list is used; the only closed list is the pronoun word class.

### Research evidence

| Question | Source (file at INT `daa4904`) | Read | Finding | Class |
|---|---|---|---|---|
| Requirement kinds | `audit_plan.py:41-49` | raw | ENTITY, ATTRIBUTE, COUNT, IDENTITY, RELATION, EVENT, GLOBAL, NEGATIVE; no INDEX kind (flaw 3 holds) | source-verified |
| Span exactness | `requirement_ledger.py:922-965`, `_source` 983-1005 | raw | requirement `text == raw[start:end]`; `source.prompt_sha256` must equal the ledger's original digest (validator 322-327) | source-verified |
| Excerpt location can bleed | `prompt_segments.py:387-391` | raw | excerpt pattern joins alnum runs with `[\W_]*`, IGNORECASE, no word boundary, so "Henry VII" can bind inside "Henry VIII". This is why rule 3 matches whole-segment tokens and rule 4 checks word cuts | source-verified |
| Dependencies | `requirement_ledger.py:931-944`, payload `validate_bindings` 446-482 | raw | v2 infers `depends_on` by strict span containment; v3 may declare same-segment entity targets. `planner_payload_version` is "3" only for v3 replies, else None (851) | source-verified |
| Trust | `generation_planning.is_trusted_generation_ledger` 25-38; coverage `assess_coverage` 855-894 | raw | COMPLETE and TRUSTED; dev profile `min_blocking_uncovered_run_units: 1` (`configs/dev.yaml:1319`), so an uncovered word makes the ledger untrusted | source-verified |
| Query spans | `auto_reference_keywords._query` 233-281 | raw | query = entity span plus affirmative ATTRIBUTE dependents' spans, merged and normalized (`normalize_ingress_text`: NFC, casefold, whitespace; `knowledge_auto_bundles.py:445`) | source-verified |
| Gate token offsets | `generation_keyword_gate._tokens`, `_views` | raw | offsets are code points into the text given; 4 views (split, apostrophes joined, ignorables skipped, both) | source-verified |
| Roster subject | `reference_prompt_compiler.reference_subject` 249-279; `generation_references.py:506` | raw | subject = the ENTITY text; allocation gates it with no ledger in hand, so the waiver must travel on `GenerationKeyword` | source-verified |
| Python `str.isupper`/`islower`, `unicodedata` | CPython 3.12.10 stdlib (project `.venv`) | documented | case predicates follow Unicode properties; NFC/NFKC per `unicodedata.normalize` | documented |

### Attack-to-test table (all in `tests/unit/test_generation_number_sense.py`; `ATTACK_TABLE` pins all 18)

| Attack | Result | Test |
|---|---|---|
| UNI-01 unaccented classifier (`vẽ ba con cho/meo`, all caps) | refused: counting position (any following word); "cho" is also a denial cue | `test_atk_239_uni_01_…` |
| UNI-02 NFD offset shift / boundary bleed | offsets are raw code points on both sides; NFD `Amélie II` admitted; a cut word or cut ENTITY refuses | `test_atk_239_uni_02_…` |
| UNI-03 ZWNJ, ZWSP, soft hyphen, word joiner | refused (`control_character`) before any waiver | `test_atk_239_uni_03_…` |
| NEG-01 negated count, caller re-request | no requested query contains the number | `test_atk_239_neg_01_…` |
| NEG-02 zero homograph (`Henry Zero`, `Zero Dogs`) | zero is a denial, never waivable | `test_atk_239_neg_02_…` |
| NEG-03 privative (`Formula-One-free`, `VIII-less`) | denial first | `test_atk_239_neg_03_…` |
| IDN-01 entity span holding an image noun, index or deixis (`Figure Two`, `Page Two`, `Number Two`, `ảnh Ba`, …) | refused | `test_atk_239_idn_01_…` |
| IDN-02 ordinal attribute, `size XL` attribute, ATTRIBUTE over the token | refused | `test_atk_239_idn_02_…` |
| IDN-03 classifier after a noun (`Ảnh ba con gà`, `Người Ba con gà`) | refused | `test_atk_239_idn_03_…` |
| (extra) two overlapping ENTITY spans | refused | `test_atk_239_idn_04_…` |
| TRS-01 planner misses the COUNT (`three white dogs`, `Ba pho tượng`, `Two pairs of shoes`, `A Dozen eggs`, `Vier Katzen`, …) | veto refuses | `test_atk_239_trs_01_…` |
| TRS-02 token outside the entity span | never waived (direct `number_waiver` rows) | `test_atk_239_trs_02_…` |
| TRS-03 payload v2 reply | never waived | `test_atk_239_trs_03_…` |
| (extra) COUNT depending on the entity | waiver proven without it, refused with it | `test_atk_239_trs_04_…` |
| HOM-01 `BA degree`, `ba người lính` | refused | `test_atk_239_hom_01_…` |
| HOM-02 `anh Ba`, `cô Năm`, `ba tôi`, `Ba tôi` admitted; `người ba`, `năm mới`, `ba người`, `năm con mèo`, `Thứ Ba`, `con thứ ba`, `Sau` refused | as stated | `test_atk_239_hom_02_…` |
| (PM triage) kinship form: admitted `ba tôi`, `ba của em`, `ba con`, `Ba của chúng tôi`, `người ba tôi`, `BA TÔI`; refused `ba con mèo`, `ba tôi và mèo`, `ba tôi tôi`, `ba toi`, `ba cua em`, `ba của`, `ba-tôi`, `năm mới`, `ba nó`, `three tôi`, `thứ ba tôi`, `ảnh ba tôi`, `tấm ba tôi` | as stated; admitted subjects pass the roster gate with `waived_numbers == {"ba"}` | `test_the_kinship_form_admits_only_a_closed_pronoun_at_the_clause_end` |
| (PM triage) ledger binding of the kinship form: `Ba tôi và mèo` (word after the pronoun), ENTITY `ba` only with `tôi` outside the span, any COUNT on `ba` (`ba` or `ba tôi`, depending on the ENTITY) | refused; ENTITY `ba tôi` in `Vẽ ba tôi.` admitted | `test_the_kinship_form_needs_the_ledger_to_bind_the_pronoun_and_no_count` |
| HOM-03 `vier Hunde`, `neuf chats` refused, `Rue Neuf` admitted; `elf` unlisted | as stated (see residual R-5) | `test_atk_239_hom_03_…` |
| FLR-01 invalid waiver, wrong offsets | raise, or keep `numeral` | `test_atk_239_flr_01_…` |
| FLR-02 untrusted ledger | never waived | `test_atk_239_flr_02_…` |
| FLR-03 count in another segment | `Henry VIII` admitted; `animals` query has no number | `test_atk_239_flr_03_…` |
| Flaw 3, name-shape limits (`Henry Second`, `anh Nhì`, `Henry 8`, `cats x Two`, `HENRY VIII`, `Henry viii`) | refused | `test_an_ordinal_numeral_character_or_non_name_shape_is_never_waived` |

**Property** `test_no_count_index_or_image_token_is_ever_admitted_property`: random multilingual words, case spellings and random ledgers (ENTITY, COUNT, ATTRIBUTE and RELATION partitions plus an optional overlapping COUNT or ATTRIBUTE; the strategy is biased towards name shapes and kinship shapes, including the adversarial forms `cua`, `toi`, `two tôi` and a trailing word). The oracle is restated independently: no ordinal, deixis or image noun is in a requested query; every admitted number word has no COUNT or ATTRIBUTE overlap and no dependent COUNT, lies inside the entity and has no weak or image noun within 2 words. It is either last, with a head inside the entity, and capitalized (name form), or a Vietnamese cardinal followed by an optional `của` and exactly one accented pronoun of the pool, which ends the clause inside the entity (kinship form). Results: `ci` profile passes with about 8% waived examples; `explore` profile 2000 passing, 0 failing, about 8% waived examples, about 5% of them Vietnamese cardinals.

### Over-block relief and residuals (bounded by the ledger, not closed by the veto; exact admitted forms: [R3_R239_HARDEN_TASK.md](R3_R239_HARDEN_TASK.md))

| ID | Instance | Now |
|---|---|---|
| R1 | `Henry VIII`, `Louis XIV`, `Formula One`, `anh Ba`, `chị Hai`, `ông Năm` as a ledger ENTITY | **admitted**, and the roster subject passes at allocation |
| R1b | `ba tôi`, `ba của em`, `ba con` (clause end) as a ledger ENTITY with no COUNT | **admitted** (kinship form) |
| R-1 | `Formula One car`, `Henry VIII wearing a crown`, `ba tôi và mèo`, `năm mới`, `Hai Bà Trưng`, `ba toi` (unaccented) | refused: a following word is a counting position (flaw-1 veto); no unaccented follower |
| R-2 | `người ba`, `dog two`, `Henry viii` (lower case) | refused: name spelling |
| R-3 | `top hat`, `first aid`, `thứ`, `sau`, `phải`, `size XL` (ATTRIBUTE) | refused: position and ordinal words (flaw 3); a number in an ATTRIBUTE span |
| R-4 | `HENRY VIII` (all capitals), digits (`Formula 1`, `Boeing 747`), CJK numerals | refused |
| R-5 (recorded residual) | German `elf` (11) is not in the VOCAB list (English "elf" collision), so `elf Hunde` stays admitted as plain words, unchanged by R-239 | PM answer Q1: kept |
| R-6 (accepted risk) | Title Case `Dog Two` as one ledger ENTITY with no COUNT is admitted (ledger and veto agree on name form) | PM answer Q2: accepted |
| R-7 | The waiver is not written into the bundle record (no schema change); the stored query still shows the number word | PM answer Q3: GEN-PIPELINE provenance follow-up |
| R-8 (accepted risk, corrected in a2) | Only `ba` has a kinship reading, so only `ba con`, `ba em`, `ba anh`, `ba chị`, `ba cháu`, `ba họ` ... at a clause end read as both kinship and a count ("three children"). They are admitted only when the ledger binds the phrase as one ENTITY with no COUNT. A comma, `;`, `!` or full stop after the pronoun still admits (`Vẽ ba con, mèo`); `:` does not. a1 wrongly listed `hai em` here; `hai` has no kinship reading and is refused | PM triage (kinship rule), a2 F1/F5 |
| R-9 | `ba nó` (his father) stays excluded: the skeleton of `nó` is the English cue `no` (VOCAB residual), and `nó` is deixis | over-block |

### PM answers (triage of attempt 1)

1. German `elf`: keep as is (pre-existing, recorded residual R-5).
2. Title Case `Dog Two`: accepted (a ledger-bound single entity with no count).
3. Waiver evidence in the bundle: no schema change now; recorded as a GEN-PIPELINE provenance follow-up.
4. Added: the closed Vietnamese kinship-follower form (K1-K3), because the user's motivating case is `ba` = father and the user's own photos dominate the knowledge store.

### Configuration audit

| Value | Configuration path | Validation | Profile | Override / failure test | Literal class |
|---|---|---|---|---|---|
| Cardinal and ordinal split, `_VIETNAMESE_CARDINALS` | `generation_keyword_gate.py:216-268` | — | — | flaw-3 rows, HOM rows, mutant M1 | safety-bound |
| `_NAME_CLOSERS` | gate | — | — | TRS-01, IDN-03, mutant M2 | safety-bound |
| `_MIN_NAME_WORD = 2` | gate | — | — | `cats x Two`, mutant M4 | safety-bound |
| `_KINSHIP_FOLLOWERS`, `_KINSHIP_POSSESSIVE` (closed Vietnamese pronoun word class, exact accents) | gate | — | — | kinship rows, mutants K1-K3 | safety-bound |
| `_WINDOW = 2` (reused) | gate | — | — | IDN-01 `Page Two` | safety-bound |
| `_SENSE_CONTAINERS` | `generation_keywords.py:89` | — | — | IDN-02, mutant M6 | safety-bound |
| `_SENSE_PAYLOAD_VERSION = "3"` | keywords | — | — | TRS-03, mutant M7 | protocol-bound |
| `max_keyword_characters`, `keyword_scripts` | unchanged | unchanged | unchanged | existing tests green | configurable (unchanged) |

No new setting, so no override test is required.

### Checks

| Check | Result |
|---|---|
| `ruff format --check` (5 changed files) | `5 files already formatted` |
| `ruff check` | `All checks passed!` |
| `mypy` (project config, `src/image_correction`) | `Success: no issues found in 235 source files` |
| Delta tests (`-n 2`, slot limiter): number_sense, keyword_gate, retrieval_attacks, retrieval, references, retrieval_config, auto_reference_keywords | 783 passed (after the kinship change; 763 in attempt 1) |
| Dependent suites: retrieval_service, image_generation (+fix_round), auto_reference_off_golden, json_depth, flux2_generation (+a2), automatic_mode | 651 passed, 1 failed (`test_json_depth::test_closed_capability_inventory`). The same failure occurs on a copy of base `daa4904` (rows for `automatic_review.py`, `wp8_live.py`, files this task does not touch), so it is pre-existing. These suites ran in attempt 1, before a behaviour-neutral refactor of the `_reference_refusal` loop and before the kinship change; they were not rerun (`not_run`, below), and the 783-test delta rerun covers both. |
| Mutants (copied allowlist tree, focused tests, `-n 2`) | 8/8 killed: M1 ordinals waivable, M2 no counting veto, M3 no capital rule, M4 one-letter head, M5 COUNT dependency ignored, M6 ATTRIBUTE overlap allowed, M7 provenance always true, M8 second overlapping entity ignored. Kinship lines: 3/3 killed: K1 unaccented followers match (1 test failed), K2 follower need not end the clause (9 failed), K3 follower may lie outside the entity (1 failed) |

### not_run

- Full suite: worktrees never run it (CLAUDE.md section 13); the PM runs it at code freeze.
- Live planner or VLM: none allowed. Every ledger here is a labelled planner double (`_prose`, `_v2`) or the real structured builder.
- `implementation_*` hash scopes: not recomputed. They change because 4 modules changed, as in VOCAB; the PM recomputes them at integration.
- R3-E2E coverage re-measure on the 60 prompts: not run (out of scope for this attempt).
- The dependent suites (retrieval_service, image_generation, flux2, automatic_mode, off_golden, json_depth): not rerun after the kinship change. They do not exercise the veto beyond the delta suites, which were rerun (783 passed).

## Handoff

- **Current status:** attempt 1 complete; changes staged with `git add`, not committed.
- **What was already done:** invariant, gate and ledger code, roster subject threading, the kinship form from the PM triage, 95 tests in the new file (18-row attack table, flaw-3 rows, kinship rows, property), 11 mutants killed.
- **What the next agent must do:** two reviewers (high risk): check the invariant against the code, hunt with `--hypothesis-profile=explore`, and check the kinship form (K1-K3) against residual R-8. The PM updates docs and notes at acceptance.
- **What must not be repeated:** the a3 VOCAB forms (`dog two`, `fig ii`, `Henry VIII's crown`) stay refused (existing tests green). No closed name list as authority. Do not widen to ordinals or position words without a new schema kind and a user decision.

## Attempt 2 (Developer, Sonnet 5.5, effort high; fixes the whole A1 review list in one attempt)

Input: `tasks/R3_R239_A1_REVIEW_CLAUDE.md` (FAIL: F1-F3 P2, F4-F5 P3), decisions 240c and 242b. Configuration impact: None (all new literals are safety-bound word lists, below). Each finding is fixed as a class.

### Fix table

| Finding | Class | Fix | Tests |
|---|---|---|---|
| F1 (P2) | Veto agrees with a sense that does not exist (allowlist too wide) | K1 reads the closed kinship noun set `_KINSHIP_NOUNS = {"ba"}` instead of every Vietnamese cardinal. The kinship form closes on `_KINSHIP_CLOSERS` (`_NAME_CLOSERS` minus `:`), since a colon introduces the counted things. Property oracle `_VIETNAMESE_KEYS` is the ground truth `{"ba"}` (not the rule restated), and the strategy now draws the closers `, : ; !` | `test_a2_f1_*` (15 count rows via TAGS and via a planner double that misses the COUNT; colon enumeration; `.`, `,`, `!` closers stay kinship) |
| F2 (P2) | Index position through an unlisted head noun | Veto-only `_INDEX_HEADS` (skeleton; English, es, de, fr, it, nl, id, unaccented vi), `_VIETNAMESE_INDEX_HEADS` (exact accents: `số mẫu kiểu lần bước phần cảnh lượt`) and `_INDEX_HEAD_PAIRS` (`ví dụ`, `phương án`, `lựa chọn`, `kết quả`, `phiên bản`). Read by `_plain_word` (head, K3) and the ±2 window, with plural and `-ies` stems. `auto_reference_safety` parity lists are unchanged | `test_a2_f2_*` (54 phrases, 4 translated prose pairs, 4 names that stay admitted) |
| F3 (P2) | Binding across tokenization boundaries (merged queries) | `number_waiver` also tokenizes every MERGED span (same merge as `_query`) and proves each token by absolute offsets; an unproven token adds its skeleton to `refused`. Rule f in the module docstring | `test_a2_f3_*` (`Louis XI, size XI tall.` and a direct `number_waiver` call, with the entity-only control) |
| F4 (P3) | Invariant lines not pinned | Tracked tests for the 3 reviewer mutants (head outside the ENTITY, kinship previous word, IDENTITY/GLOBAL overlap) | `test_a2_f4_*`; the property strategy now draws IDENTITY and GLOBAL, the oracle accepts only ENTITY, RELATION, EVENT overlaps |
| F5 (P3) | Docs | R-8, rule 4 K1/K2, rule 5 and stale line numbers corrected in this file; module docstrings state rule f and the caller-typed meaning of STRUCTURED (review N2) | docs |
| Sibling (pre-existing at base) | A number spelled so the detector does not see it | `_marked_roman`: a Roman skeleton with a combining mark (`VIIÌ`, `V̈III`, `IÌ`) is NUMERAL and never waivable. The Vietnamese words `vì`, `xì`, `lì` (skeleton `vi xi li`) stay plain words, but in capitals (`XÌ`, `_shouted_roman_word`) they refuse | `test_a2_sibling_*` |

### Sibling sweeps (class level)

| Class | Forms probed | Result |
|---|---|---|
| F1 | 12 non-`ba` cardinals x pronoun (`năm con`, `mười con`, `trăm con`, `nghìn con`, `ngàn con`, `mươi con`, `hai em`, `sáu chị`, `bốn anh`, `tám cháu`, `bảy con`, `chín cháu`), `hai chúng tôi`, `mười họ`, `hai của em`; `ba con:` colon; `ba tôi` with `.` `,` `!`; unaccented `ba toi`; English or other-language cardinals before a pronoun | all refused except the three closers, which stay admitted; no kinship form outside `ba` |
| F2 | The review's 27 admitted and 9 refused English heads, plurals, 5 es/de/fr heads, the Vietnamese list incl. `bản Hai`, `phiên bản Ba`, `khung Hai` (these are excluded earlier by the `ban` denial cue or the weak nouns) | refused; names without a head (`Toy Story Two`, `Henry VIII`, `Rocky Two`, `anh Hai`) stay admitted |
| F3 | Roster subject (ENTITY text only, no merge), per-raw-text offsets, joined-apostrophe view, merged spans of overlapping or touching attributes, multi-range merges | the only gap was merged spans; the others fail closed |
| Sibling | marked Roman: grave, diaeresis, acute, decomposed and composed forms, 2-letter non-Vietnamese skeletons (`iì`), all-caps `XÌ`; compat forms (`Ⅷ`, fullwidth) refuse earlier; Cyrillic and Greek look-alikes are script-mixed; a marked English cardinal (`Twö`, skeleton `two`) is detected as a cardinal and goes through the normal sense proof | refused; `ví da`, `vì sao`, `Louis Xì` stay admitted (Vietnamese words, not Roman spellings) |

### New and corrected residuals (bounded by the ledger; R-8 and R-10 fail open when the ledger errs, see [R3_R239_HARDEN_TASK.md](R3_R239_HARDEN_TASK.md))

| ID | Instance | Now |
|---|---|---|
| R-8 | corrected in the a1 table above | only `ba` + closed pronoun |
| R-10 (recorded residual) | The index-head list is open. Unlisted index nouns still pass the name form when the ledger binds them as one ENTITY and no listed word is within two words: probed `Episode Two`, `Season Two`, `Volume Two`, `Act Two`, `Size Eight`, `Model Two`, `Mark Two`, `Rank Two`, `Tier Two`, and a head three words away (`Draft of Henry VIII`). Several are real sequel or product names. The window is two words by design | accepted (the flaw-1 tradeoff applied to heads); the effect is a wrong roster subject, never a count |
| R-11 | Title-case or lower-case `Vì`, `Xì`, `Lì` are Vietnamese words and are not read as Roman numerals; the skeleton collisions of the unaccented heads (`so`, `mau`, `canh`, ...) over-block names such as `Mau Hai` | accepted over-block |
| R-12 | Capitals `VÌ`, `XÌ`, `LÌ` refuse in every keyword (all-capitals Vietnamese words are over-blocked) | accepted over-block |

### Configuration audit (a2 delta)

| Value | Configuration path | Validation | Profile | Override / failure test | Literal class |
|---|---|---|---|---|---|
| `_KINSHIP_NOUNS` = `{ba}` | `generation_keyword_gate.py` | — | — | `test_a2_f1_*`, mutant G1 | safety-bound |
| `_KINSHIP_CLOSERS` | same | — | — | colon test, mutant G2 | safety-bound |
| `_INDEX_HEADS`, `_VIETNAMESE_INDEX_HEADS`, `_INDEX_HEAD_PAIRS` | same | — | — | `test_a2_f2_*`, mutants G3-G5, G12 | safety-bound (open list, R-10) |
| `_VIETNAMESE_ROMAN_WORDS` | same | — | — | `test_a2_sibling_*`, mutants G7, G8 | safety-bound |

No setting, schema or profile changes, so no override test applies. Every retained literal of the changed path is classified above or in the a1 table; none is `defect`.

### Mutants (a2; copied allowlist tree, import origin asserted, focused tests number_sense + keyword_gate, `-n 2 -x`, slot limiter)

| Mutant (changed line) | Result | First failing test |
|---|---|---|
| G1 kinship nouns = all cardinals | KILLED | `test_no_count_index_or_image_token_is_ever_admitted_property` |
| G2 kinship closers accept colon | KILLED | `test_a2_f1_a_colon_after_the_kinship_pronoun_is_an_enumeration` |
| G3 window ignores index heads | KILLED | `test_a2_f2_an_index_head_noun_keeps_the_number_refused` |
| G4 Vietnamese accented heads dropped | KILLED | `test_a2_f2_an_index_head_noun_keeps_the_number_refused` |
| G5 index pairs dropped | KILLED | `test_a2_f2_an_index_head_noun_keeps_the_number_refused` |
| G6 merged spans not proven | KILLED | `test_a2_f3_a_number_made_only_by_merged_spans_is_never_lifted` |
| G7 marked Roman not refused | KILLED | `test_a2_sibling_a_marked_roman_numeral_is_never_admitted` |
| G8 shouted Roman word admitted | KILLED | `test_a2_sibling_a_marked_roman_numeral_is_never_admitted` |
| G9 head may lie outside the ENTITY (F4 M1) | KILLED | `test_a2_f4_the_name_head_must_lie_inside_the_entity_span` |
| G10 kinship previous word unchecked (F4 M2) | KILLED | `test_a2_f4_the_word_before_a_kinship_noun_must_be_plain` |
| G11 IDENTITY and GLOBAL may overlap (F4 M3) | KILLED | `test_a2_f4_only_entity_relation_and_event_may_overlap_a_waived_number` |
| G12 plural index heads missed | KILLED | `test_a2_f2_an_index_head_noun_keeps_the_number_refused` |

12/12 killed. G9-G11 are the three survivors of the A1 review (F4). Mutants never replace the tracked tests.

### Checks (a2)

| Check | Result |
|---|---|
| `ruff format --check` (gate, keywords, number-sense test) | `3 files already formatted` |
| `ruff check` (same) | `All checks passed!` |
| `mypy` (project config, `src/image_correction`) | `Success: no issues found in 235 source files` |
| Delta and dependent tests (`-n 2`, slot limiter): auto_reference_keywords, auto_reference_off_golden, generation_keyword_gate, number_sense, generation_references, generation_retrieval (+attacks, +config, +service), image_generation (+fix_round, +followup) | 1314 passed in 123 s (number_sense alone: 192 passed) |
| Property, `--hypothesis-profile=explore` | 2000 passing, 0 failing, 248 invalid; 5.2% number word waived, 1.96% Vietnamese cardinal (`ba`) waived |

### not_run (a2)

- Full suite: worktrees never run it; the PM runs it at code freeze.
- `test_json_depth::test_closed_capability_inventory`, flux2_generation, automatic_mode: not rerun; they do not exercise the gate beyond the delta suites (the a1 failure there is pre-existing at base).
- Live planner or VLM: none allowed. Every ledger is a labelled planner double or the real structured builder.
- `implementation_*` hash scopes: not recomputed (the PM does it at integration, as in a1).
- R3-E2E coverage re-measure: out of scope.
- Docs, notes and lessons: the PM updates them once at acceptance (decision 113).

### Handoff (a2)

- **Current status:** attempt 2 complete; changes staged with `git add`, not committed.
- **What was already done:** F1-F5 and the marked-Roman sibling fixed as classes with sweeps; new tests in `tests/unit/test_generation_number_sense.py` (192 pass in the file); property oracle and strategy tightened; targeted mutants.
- **What the next agent must do:** delta re-review only (decision 112 rule 5): each finding fixed, no regression in the changed lines (`_kinship_form`, `_index_head`, `_has_index_head`, `_marked_roman`, `_shouted_roman_word`, the `number_waiver` merged loop). The PM decides whether R-10 to R-12 are accepted.
- **What must not be repeated:** the 1314-test rerun on these bytes, the a1 probes (now tracked tests), and the explore property run on these bytes.

## Attempt 3 (Developer, Sonnet 5.5, effort medium; fixes the A2 review list)

| Finding | Fix | Tests |
|---|---|---|
| A2-1 (P2) head + modifiers | New `_HEAD_REACH = 4` (safety-bound): index heads and head pairs are read over the 4 words before the number plus the 2 after (`generation_keyword_gate.py`, `_waivable` window). Four covers a two-word head plus two modifiers (`ví dụ mới tốt Hai`) and a one-word head plus two (`Final Big Example Two`); wider would over-block unrelated names (fail-closed either way). Image-noun window stays ±2 | refusal rows `ví dụ mới Hai`, `ví dụ lớn Hai`, `lựa chọn mới Hai`, `kết quả tốt Ba`, `ví dụ lớn đẹp Hai`, `Big/Final Big Example Two`, `New Example Two`, `Final Result Three`; prose `Dùng ví dụ mới Hai.`, `Dùng lựa chọn mới Hai.`; `Toy Story Two`, `Henry VIII`, `anh Hai` still admitted |
| A2-3 (P3) size | `size`/`sizes` added to `_INDEX_HEADS`, `cỡ` to `_VIETNAMESE_INDEX_HEADS` | `Size Eight`, `cỡ Tám`; `Shoes in Size Eight.` refused with an ENTITY binding. Test fixture `size XI` in the merged-span test renamed `fit XI` (size is now a veto word) |
| A2-2 (P3) plurals | Listed `indices schritte beispiele voorbeelden stappen`; comment now says regular English plurals plus the listed ones; other foreign plurals stay R-10 | `Indices Two`, `Schritte Zwei`, `Beispiele Zwei`, `Voorbeelden Twee`, `Stappen Twee` |

Configuration audit: no settings; `_HEAD_REACH` is safety-bound, the added words are safety-bound veto-only list entries.

Checks: delta tests (`number_sense` + `keyword_gate`, `-n 2`, slot limiter) 589 passed; `ruff format --check`: "236 files already formatted"; ruff check and mypy on the changed module clean.
Mutants (copied allowlist tree): reach 4→2 killed; remove `cỡ` killed; remove `size sizes`→`sizes` killed; remove `indices` killed; reach 4→3 **survived**: every 4-word pair-plus-two-modifier input tried is already refused or excluded by other gate rules, so reach 4 vs 3 is defence in depth with no distinguishing input found (not a test gap I could close).
not_run: dependent suites (no change outside the veto), explore property.
Residual: R-10 still covers unlisted index nouns (`tập`, `episode`, `season`, `volume`, `tier`) and other foreign plurals.
