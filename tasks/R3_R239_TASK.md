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

1. **Kind:** the token is a cardinal number word (any listed language) or a Roman numeral. Never waived: image nouns, index markers, deixis or position words, ordinals (`first`, `second`, `thứ`, `nhì`, ...), zero words and numeral characters (digits, `Ⅷ`, CJK numerals). (`_waivable_number`, gate:754)
2. **Provenance:** the ledger is COMPLETE and TRUSTED, and it is bound to the prompt digest (checked again inside `number_waiver`). Every requirement is user-typed (STRUCTURED), or the planner reply is payload v3. (`_sense_provenance`, keywords:168)
3. **Binding:** the token is found at the same offsets when the gate tokenizes the whole prompt segment, so a token made by a slice or by boundary bleed never matches. It lies inside the keyword's own affirmative ENTITY span. Every requirement overlapping it is an ENTITY, RELATION or EVENT outside the negative scope, and this ENTITY is the only one. A COUNT, ATTRIBUTE, NEGATIVE, IDENTITY or GLOBAL requirement overlapping the token refuses. A COUNT that depends on the ENTITY refuses. (`number_waiver`, keywords:176)
4. **Deterministic veto agrees** (`number_in_name_position`, gate:971), read on the authoritative prompt. Two shapes are allowed, and both need:
   - Neither the token nor the ENTITY span cuts a word.
   - No image noun, weak noun or index marker lies within 2 words either side.

   **Name form** (N):
   - N1. After the token come only spaces, then the end of the segment or one of `, . ; : ! ? ) ] } " ” »`. **Any other following word vetoes** (unless the kinship form holds): an unlisted classifier (`pho`), a plural, a partitive or an adjective. This is the counting position, and it needs no classifier list.
   - N2. Before the token come spaces, then a plain head word of at least 2 letters inside the ENTITY. The head is not a number, ordinal, image noun, weak noun, index marker or deixis word.
   - N3. The token starts upper case (a Roman numeral is all upper case), and its segment holds a lower-case letter.

   **Kinship form** (K; added by the PM triage of attempt 1 for `ba` = father; `_kinship_form`, gate:931):
   - K1. The token is a Vietnamese cardinal (`ba`, `hai`, `năm`, ...). An English or other number word never qualifies.
   - K2. After the token come spaces only, an optional `của`, then exactly one closed Vietnamese personal or possessive pronoun (`_KINSHIP_FOLLOWERS`, gate:341: `tôi tao mình em anh chị con cháu nó họ`, `chúng tôi`, `chúng ta`, `chúng mình`). The pronoun is matched on its exact accented form (NFC and case-folded; no unaccented folding). The whole chain lies inside the ENTITY span, and then only a clause end as in N1 may follow. Any other word before or after the pronoun vetoes, since `con` is also a classifier (`ba con mèo`).
   - K3. A word before the token inside the ENTITY span must be a plain word (as in N2).
   - `nó` is listed, but its skeleton `no` is an English denial cue, so `ba nó` is still excluded earlier (and `nó` is deixis).
5. **Query and subject:** the normalized query and the roster subject (the same ENTITY text) lift a skeleton only if every occurrence of it was proven. `GenerationKeyword.waived_numbers` carries that skeleton set to allocation.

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

### Over-block relief and residuals (each fails closed)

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
| R-8 (accepted risk) | At a clause end, `ba con`, `hai em`, `ba anh` read as both kinship and a count ("three children"). The kinship form admits them only when the ledger binds the phrase as one ENTITY with no COUNT | PM triage (kinship rule) |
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
| `_NAME_CLOSERS` | gate:332 | — | — | TRS-01, IDN-03, mutant M2 | safety-bound |
| `_MIN_NAME_WORD = 2` | gate:336 | — | — | `cats x Two`, mutant M4 | safety-bound |
| `_KINSHIP_FOLLOWERS`, `_KINSHIP_POSSESSIVE` (closed Vietnamese pronoun word class, exact accents) | gate:341, 359 | — | — | kinship rows, mutants K1-K3 | safety-bound |
| `_WINDOW = 2` (reused) | gate | — | — | IDN-01 `Page Two` | safety-bound |
| `_SENSE_CONTAINERS` | `generation_keywords.py:89` | — | — | IDN-02, mutant M6 | safety-bound |
| `_SENSE_PAYLOAD_VERSION = "3"` | keywords:93 | — | — | TRS-03, mutant M7 | protocol-bound |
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
