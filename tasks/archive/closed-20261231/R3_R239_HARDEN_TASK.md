> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-R239-HARDEN Attempt 1: veto class fixes (Developer, Sonnet 5.5, effort high)

- **Branch/worktree:** `r3-r239-harden-20261010` from INT `33120ba` (`.tmp/worktrees/r3-r239h`). High risk: the veto decides which words fetch reference images.
- **Input:** `tasks/R3_R239_SUPP_REVIEW_GEMINI.md` (FAIL: F1-F4 P2, F5 P3, all reproduced with a ledger that misses the COUNT). User design (decision 242b): sense from the trusted ledger, rules only cross-check, every language, fail closed.
- **Configuration impact:** None. No setting changed; all new literals are fixed safety invariants of the veto (classified below). No profile or example changes.
- **Research evidence:** no external library behaviour added. Inspected here: `_skeleton`/`skeleton_text` (installed code; `Größe` -> `grosse`, `Groesse` -> `groesse`, `Maß` -> `mass`, `bände` -> `bande`), `_Token.folded` is NFC case-folded and keeps marks (used for exact Vietnamese heads). Class: code inspection and tracked tests.

## Invariant

A waived number word is admitted only if the ledger binds it in one ENTITY **and** the veto finds name form. The veto refuses (fail closed) when any of these holds:

1. any veto word (index head of any concept in any covered language, image noun, weak noun, index marker) lies in `_head_scope`: `_HEAD_REACH = 4` words before the number, `_HEAD_AFTER = 2` after, applied by one helper to one predicate (`_veto_word`); a two-word head counts when its last word is in scope;
2. what follows the number (after spaces) is not the end of the segment or a `_CLAUSE_CLOSERS` character; the colon is not one (one list for name and kinship forms);
3. name spelling and name head rules N2/N3 or the closed kinship form K1-K3 fail (unchanged).

## Fix table (class, root cause, sibling sweep)

| ID | Class and root cause | Fix | Siblings swept |
|---|---|---|---|
| F1 | Closer list parity: `_NAME_CLOSERS` kept `:` while `_KINSHIP_CLOSERS` dropped it, so `Dogs Two: a retriever and a poodle` closed a name | one `_CLAUSE_CLOSERS` without `:` (the two lists and the optional `closers` parameter are gone) | every remaining closer `, . ; ! ? ) ] } " ” »` still closes a name (test); `:` fullwidth colon, `-`, em dash, `(`, `&`, `/` do not (test); count nouns in en/es/de/fr/it/nl/id/vi with `:` (test); kinship `ba con:` (test). No other closer list exists (`grep closer` in the four generation modules) |
| F2/F3 | Vocabulary parity: the head list was English-heavy; Spanish, French, German, Italian, Dutch, Indonesian had 1-3 forms and no size or measure heads | new module `generation_index_heads.py`: **one table keyed by concept** (69 concepts, 1048 forms incl. index, part, chapter, episode, season, volume, act, step, option, version, size, measure, series, edition), each with singular and plural forms in all 8 covered languages. `_row` takes every language as a required argument. The gate derives `_INDEX_HEADS` (skeletons, so accented and folded spellings and German `ae/oe/ue/ss` transliterations match), `_EXACT_INDEX_HEADS` (marked single-word Vietnamese heads, exact: `lần` is a head, `Lan` a name) and `_INDEX_HEAD_PAIRS` | all 8 languages x all concepts by the parity test; every form as written, lower-cased, folded and (de) transliterated, singular and plural, vetoes its number; a plain name with the same number stays admitted (control) |
| F4 | Reach asymmetry: index heads read 4 words, weak nouns, image nouns and markers read 2 | `_head_scope` + `_veto_word` + `_veto_scope`: one reach and one predicate for all four lists; two-word heads are measured from their last word (the old pair rule needed both words in scope, so `ví dụ` + 3 modifiers escaped) | all 14 veto words (weak, image, glued, index heads of en/de/vi, marker `nr`, Vietnamese weak and image nouns, `ví dụ`) refuse at 0-3 modifiers and are admitted at 4 (test); the review's `khung/trang/tấm mới đẹp Hai` (test) |
| F5 | Untruthful docs: "each fails closed" | `R3_R239_TASK.md` headings corrected; residuals below list the exact admitted forms; a tracked test pins them | see residuals |

`_WINDOW = 2` stays only where it mirrors `auto_reference_safety` (weak noun near deixis in `_joined_reference`, a refusal list, not the veto).

## Residuals (what is still admitted when the ledger errs)

The veto is a cross-check, not a classifier. If the ledger binds a span as one ENTITY and misses the COUNT or index, **these forms are still admitted** (tracked in `test_harden_f5_the_documented_residual_forms_are_still_admitted`):

| ID | Admitted forms (probed, ledger-level) | Status |
|---|---|---|
| R-6 | Title-case plural or count noun, one number, clause end: `Dogs Two.`, `Cats Three!` (the colon form is refused now) | accepted risk, fails open on a ledger miss |
| R-8 | `ba con`, `ba em`, `ba anh`... at a clause end with `. , ; !` (three children read as "my father" plus a pronoun) | accepted risk, fails open on a ledger miss |
| R-10 (open list) | Unlisted index nouns: `Model Two`, `Mark Two`, `Rank Two`, `Lesson Two`, `Game Two`, `Disc Two`, `Album Two`, `Track Two`, `Screen Two`, `Camera Two`, `Angle Two`, `Look Two`, `Style Two`, `Mode Two`, `Grade Two`, `Class Two`, `Wave Two`, `Module Two`, `Unit Two`; foreign `Modelo Dos`, `Clase Dos`, `Modell Zwei`, `Klasse Zwei`, `Model Twee`, `Phiên Hai` (a1 listed `Série Deux` and `Seri Dua` by mistake: both are refused, F3 of the a1 review). Closed here: `Episode`, `Season`, `Volume`, `Act`, `Tier`, `Size`, `Measure`, `Series`, `Edition`, `Chapter`, `Part` in all 8 languages. A head more than 4 words away is also admitted | accepted; the effect is a wrong roster subject |
| R-13 (new) | Unaccented Vietnamese spellings of marked single-word heads that are also names: `Chuong Hai`, `Tap Hai`, `Mua Hai` (marked heads match exactly by design; the unaccented `So/Mau/Canh/Muc Hai` are admitted too, see R-19) | accepted |
| R-14 (observation, not changed) | Italian `due`, `cinque` and other cardinals missing from `_CARDINAL_WORDS` are not number tokens at all, so the waiver never applies to them; the lists mirror `auto_reference_safety` | pre-existing, out of scope |

### Measured over-blocks of this change (fail closed)

Compared with `33120ba` on the veto alone. After the a2 preposition stop (below) only the colon rows remain:

| Prompt | Before | Now | Cause |
|---|---|---|---|
| `Henry VIII: a king.`, `Rocky Two: the sequel.`, `Vẽ chị Hai: dễ thương.` | admitted | refused (R-15, PM decision: stays refused) | the colon no longer closes a name (F1) |
| `A photo of Henry VIII.`, `A photograph of Henry VIII.`, `A page about Henry VIII.`, `A frame of Toy Story Two.` | admitted | admitted again (a1 stage 2) | preposition stop |
| a1 collisions: `Vẽ Lê Văn Tám.`, `Nguyễn Văn Hai`, `Vẽ dì Hai.`, `Rock Band Two`, `Draw Tomas Two.`, `The fall of Louis XVI.`, `A lot of Henry VIII.`, `A tour of Henry VIII.` | admitted | refused in a1 (a1 review F1, F3), **admitted again in a2** | marked words match exact marked forms only; colliding forms flagged `~` |
| `Foto de Luis XIV.`, `Foto van Willem II.` (image noun, flagged preposition, numbered name) | admitted | refused (a2, fail closed, R-20) | `de di du con van met su` stop nothing |

## A1 stage 2: preposition stop (PM decision, pending user review)

Rule: the reach of **image nouns and weak nouns** (not index heads, markers or two-word heads) stops at the nearest subject preposition that has at least one word between it and the number. `_head_scope` returns `(low, high, run)`; `_reference_noun` reads `words[run:high]`, `_index_word` and the pairs read the full reach. One table, `SUBJECT_PREPOSITIONS` in `generation_index_heads.py`, one required entry per covered language: en `of about showing featuring with`, vi `về của với cho`, es `de sobre con`, de `von über mit`, fr `de du des sur avec`, it `di del della su con`, nl `van over met`, id `dari tentang dengan`. Skeleton match, except marked Vietnamese words (exact: `về` stops, unaccented `ve` does not). **Superseded by attempt 2 below for the table contents and matching:** every marked word matches exactly, colliding prepositions are flagged and stop nothing, `cho` is gone, `vom`, `del`, `dello`, `dei`, `degli`, `delle` are added.

Guards kept: `Photo Two of Henry` (no preposition before the number), `Photo Number Two`, `photo of Take Two` / `Chapter Two` (index head after the preposition), `sample of Henry VIII` (`sample`, `example`, `version`... are also index heads, so they keep refusing), `A photo of Two` (a preposition adjacent to the number does not stop, and a preposition is never a name head in N2), ordinals by their own rules.

| Check | Result |
|---|---|
| Table pin + stop test, 8 languages x nouns x prepositions (written and folded), each with a no-preposition control | passed |
| Reviewed rows (`A photo of Henry VIII.`, `A page about Henry VIII.`, `Ảnh của anh Hai.`, 7 refusals) and trusted-ledger rows (`A photo of Henry VIII.`, `A page about Henry VIII.` admitted; `Photo Two of Henry` refused) | passed |
| New property (language x noun x preposition x 0-2 modifiers x number x closer): stop admits, bare noun refuses, index head refuses; `--hypothesis-profile=explore` | 2000 examples passed; the a1 property also passed in explore |
| Delta files `test_generation_index_heads`, `_number_sense`, `_keyword_gate`, `_retrieval_attacks` (`-n 2`) | all passed |
| ruff format/check, mypy (gate, heads) | clean |
| Mutants P1 (no stop), P2 (index words stopped too), P3 (table word dropped) | all killed |

New residuals (what is admitted when the ledger errs): **R-16** corrected (a1 review F3): `Draw the Two.` and `A photo of the Two.`-like article forms are admitted (the article is neither a stop nor a veto word; test-pinned); so are `Photo of a Henry VIII.`, `Draw a frame of nice Two.` and `Draw a page of nice Two.` (the stop reads the subject alone). **R-17** `con` (es, it) is also the Vietnamese classifier, so `ảnh con mèo Hai`-like text stops the noun's reach at `con`. **R-18** superseded by attempt 2: the colliding prepositions are flagged `~` and stop nothing. Unaccented Vietnamese prepositions never stop (fail closed).

## Literal classification (changed path)

| Literal | Class |
|---|---|
| `_CLAUSE_CLOSERS` | safety-bound (counting-position boundary) |
| `_HEAD_REACH = 4`, `_HEAD_AFTER = 2` | safety-bound (documented over-block tradeoff) |
| `SUBJECT_PREPOSITIONS` | safety-bound, open list (a missing preposition only keeps refusing) |
| `INDEX_CONCEPTS` forms, `COVERED_LANGUAGES`, German transliteration table | safety-bound, open list (R-10) |
| `_NUMBERS`, `_MODIFIERS`, `_NAMES`, `_STILL_ADMITTED` in the new test | test-only |

## Checks

| Check | Result |
|---|---|
| `ruff format --check` (gate, index heads, new test) | `3 files already formatted` |
| `ruff check` | `All checks passed!` |
| `mypy` (gate + index heads) | `Success: no issues found in 2 source files`; the new test file has no error of its own (the 164 errors printed when it is added come from older test files: `test_correction_pipeline` 129, `test_reviewed_fork` 43, `test_correction_runtime` 32 ...; not touched) |
| Delta tests (`-n 2`, slot limiter): new `test_generation_index_heads.py`, `test_generation_keyword_gate.py`, `test_generation_number_sense.py`, `test_generation_retrieval.py`, `_attacks`, `_config`, `test_generation_references.py` | all passed, no failure |
| New Hypothesis property (head concept x language x 0-2 modifiers x number x closer, ledger mislabels ENTITY) with a name-head control per example, `--hypothesis-profile=explore` | 2000 examples passed, 94 invalid, 2.3% ledger not buildable (the direct veto assertion runs first) |
| Existing number-sense property, explore profile | `not_run` (unchanged invariant; the ci profile passed) |

## Mutants (changed lines, copied allowlisted tree `.tmp/harden/mut`, focused file `-x`, `-n 2`)

| # | Mutant | Result |
|---|---|---|
| M1 | `:` back in `_CLAUSE_CLOSERS` | killed (F1 test) |
| M2 | `_HEAD_REACH` 4 -> 3 | killed (reach test) |
| M3 | weak nouns dropped from `_veto_word` | killed |
| M4 | image nouns dropped from `_veto_word` | killed |
| M5 | German transliteration dropped | killed |
| M6 | marked Vietnamese exact heads not matched | killed |
| M7 | pair scope not widened to the left | killed (`ví dụ` reach) |
| M8 | marked Vietnamese heads matched by skeleton (`Lan Hai` becomes a head) | killed |
| M9 | table row spelling wrong (`bab` -> `xx`) | **survived** the generated table tests (they iterate the table itself), killed after the reviewed-case table used `Lihat Bab Dua.`: `Gambar Bab Dua` in the review is vacuous because `gambar` is an image noun |
| M10 | plural forms ignored | killed (property) |

Limit found: a misspelled table form is only caught where a reviewed-case row names it; the parity test proves coverage (a form exists), not spelling. Reviewers may sample forms.

## not_run

Full suite (CI is canonical), ruff and mypy repeats, explore profile of the older number-sense property, any live or GPU test (none apply), a native-speaker review of the 908 non-English forms (assumption: translations are mine, unverified by a second source).

## Handoff

- **Current status:** implemented, self-reviewed on the single-pass checklist, `git add` pending for the PM.
- **What was already done:** F1-F5 as above; files: `src/image_correction/generation_index_heads.py` (new), `generation_keyword_gate.py`, `tests/unit/test_generation_index_heads.py` (new), `tasks/R3_R239_TASK.md` (two headings), this file.
- **What the next agent must do:** two reviewers: check the table translations in at least three languages, the over-block table, residual truthfulness (run the `_STILL_ADMITTED` rows), hunt with `--hypothesis-profile=explore`. The PM decides the photo-of question and updates docs and notes at acceptance.
- **What must not be repeated:** adding one more form to one list; the class is the table and the single reach helper.


## Attempt 2: collision class, compounds, corrections (Developer, Sonnet 5.5, effort high)

- **Input:** `R3_R239_HARDEN_A1_REVIEW_CLAUDE.md` (FAIL: F1, F2 P2; F3, F4 P3) and `R3_R239_HARDEN_LANG_REVIEW_GEMINI.md`. **Configuration impact:** None (fixed safety invariants of the veto, classified below).
- **Research evidence:** no external library behaviour. Code inspection only: `_fold` (NFKC plus casefold, so `ß` folds to `ss` and `Maß` is the unmarked `mass`), `_skeleton`, `vietnamese_syllable`; installed `ruff` (rule SIM905 rejects `"..".split()` literals). Translation findings are the reviewers' language knowledge, not a second primary source (class: assumption). No dictionary or name list is installed, so the stoplist is hand-built from the reviews plus a sweep of the 811 table skeletons (also against `vietnamese_syllable`).

### Invariants (root cause: language-agnostic ASCII skeletons)

1. **Marked words match exact marked forms only.** `_form_keys` builds the keys of a table word; a prompt token is keyed by its folded spelling if marked, else by its skeleton (`_table_key`). A marked token is a head or preposition only when it equals a marked table word as written: `dễ`, `để`, `văn`, `chó`, `dì` are not `de`, `van`, `cho`, `di`. Two-word heads use the same keys (`vi du` unaccented still matches `ví dụ`; `vì đủ` does not).
2. **Collisions are removed from the global sets** (chosen over matching only where a language is evidenced: the gate has no language signal). A single-word form whose accent-stripped spelling is also a common word or given name of any covered language ends with `~` in the table. Unmarked, it matches nothing (declared residual R-19); marked, it matches only as written (`bände~` matches `Bände` and `Baende`, not `Bande`; `größe~` matches `Größe` and `Groesse`, not `Große`; `über~` matches `über` and `ueber`, not `Uber`). The form stays in the table, so every concept keeps a singular and plural in all 8 languages.
3. **Tracked collision test** (`test_no_matched_single_word_table_form_equals_a_collision_stoplist_word`): no matched single-word form of the 69 concepts or of `SUBJECT_PREPOSITIONS`, and no compound tail, equals a word of `_COLLISION_STOPLIST` (8 languages plus given names). `test_every_flagged_table_form_is_a_stoplist_word_so_no_flag_goes_stale` fails on a stale flag; every stoplist word (written, Title, UPPER) is neither a head nor a preposition. The marked-variant test enumerates over 5000 one- and two-mark spellings of every table skeleton and checks invariant 1 (the property over marked Vietnamese syllables the review asked for).
4. **German and Dutch closed compounds (F2):** a token that ends with a de or nl single-word head (tail of at least 4 letters, stem of at least 3, never a tail that is also an English table word, so `Greatest` is not `test`) is a head. Marked tokens match marked tails (`Schuhgröße`), unmarked ones skeleton and transliteration tails (`Schuhgroesse`, `Bildnummer`, `Seitenzahl`, `Schoenmaat`, `Hausnummer`, `Buchkapitel`). New de forms `zahl`, `indexe`. Other languages stay whole-word (test).
5. **Pair reach (sibling found by my sweep):** a two-word head after the number counted only when both words were in reach, so `Rocky Hai, the ví dụ` escaped while `Rocky Hai, the Take` was refused. The word nearest the number now decides on both sides (`words[low-1:high+1]`).

### Fix table

| ID | Fix | Evidence |
|---|---|---|
| Opus F1 | invariant 1, prepositions use the same keys | 11 refused rows (`khung dễ thương Hai`, `khung chó đẹp Hai`, `trang dì mới Hai`...) and the admitted names `Lê Văn Tám`, `Nguyễn Văn Hai`, `chú Văn Ba`, `dì Hai`, `dì Ba`, `sư Ba`, `anh Ba`; trusted-ledger rows |
| Opus F2 | invariant 4 | 12 compound rows (de, nl) refused, 7 stem and language controls |
| Opus F3 | residual and over-block tables above corrected to observed behaviour | 30 pinned residual rows, `test_harden_a2_f3_*` |
| Opus F4 | `Draw the best of/with/von/mit/sur/avec/dari/của Two.` refused (a preposition is never a name head); after-number reach tested for 7 veto words at 1, 2 and 4 words | mutants MR2, MR3 now killed (M6 is the pair form) |
| Gemini high | flagged `so canh muc mau pha` (vi, removed), `toma tomas tomo muestra`, `band bände fall fälle charge rang ränge reiter zug`, `ensemble lot lots tour tours stade`, `insieme voce voci campione campioni`, `bedrijf bedrijven`, `seksi`, `still`; replaced vi `kích`, `phiên`, id `uji` by `kích cỡ`, `bản in, bản khắc`, `uji coba, ujian`; fr plural `indices, index`, `plan` added; de `indexe`; nl `keuzen opnamen ronden etappen fasen`; vi `tùy chọn`; prepositions `vom dello dei degli delle`, es `del`; vi `cho` removed (it means give, for) | reviewed rows |
| Opus translation flags | fr `cadrage` plus `plan`; vi `cú quay` replaced by `cảnh quay, cú máy`; added vi `kỳ` (edition), `tầng` (level), `đợt` (batch), fr `volet` (part), de `zahl` | rows |

### Decisions and recorded rejections

- `Rock Band Two` is **admitted** (a game and band name; `band` is German volume only, residual R-19 `Band Zwei`). `Still Two` moved from refused to R-19 (English adverb); `Stills Two` stays refused.
- Prepositions flagged (stop nothing): es and fr `de`, fr `du`, it `di su con`, es `con`, nl `van met`, de `über`. Each is the unaccented spelling of a very common Vietnamese word or an English word or name (`de` dễ/để, `di` đi/dì, `du` dù/dữ, `su` sự/sử, `con` classifier, `van`, `met`). **R-20 cost:** `Foto de Luis XIV.` and `Foto van Willem II.` are refused (fail closed); `Bild von Ludwig XIV.`, `Portrait de Louis XIV.`, `Ritratto di Luigi XIV.` are admitted (`portrait`, `ritratto` are not image nouns). Kept despite an unaccented Vietnamese homograph: `mit` (mít), `von` (vốn), `vom`, `del`, `des`. This is a product tradeoff for the user.
- Gemini points **not applied** (low confidence, medium confidence with a dominant head sense, or contradicted): nl `slot` (English `slot` is a head and shares the skeleton), `laag`, `steekproef` versus `monster` or `staal` (`monster` is an English word), de `folge`, `seri` (low), fr `rang` (English past tense; de `rang` is flagged). The Gemini missing-heads inventory (`lesson class rank grade track disc room speed angle height weight width`) stays open list R-10: each is a very common word whose addition risks new over-blocks, not a translation correction.
- Opus MR1 (adjacent preposition) stays equivalent.

### New residuals (what is admitted when the ledger errs; test-pinned)

**R-19:** `Band Zwei`, `Fall Zwei`, `Charge Zwei`, `Rang Zwei`, `Reiter Zwei`, `Zug Zwei`, `Zahlen Zwei`, `Grosse Acht` (ß written ss), `Mass Acht` (`Maß`, `Maße` and `-maß` compounds are refused since a3), `Lot Deux`, `Tour Deux`, `Ensemble Deux`, `Stade Deux`, `Insieme Due`, `Voce Due`, `Campione Due`, `Bedrijf Twee`, `Toma Dos`, `Tomo Dos`, `Muestra Dos`, `Seksi Dua`, `Still Two`, and unaccented Vietnamese `Pha Hai`, `So Hai`, `Canh Hai`, `Muc Hai`, `Mau Hai`. **R-20:** the refused `Foto de/van ...` prompts above. **R-21:** a marked spelling that is not a table word (`Séction Two`, a stray accent) is a name by invariant 1; Vietnamese typed without marks is matched only through the explicit unmarked extras (`buoc cuon loai luot`). **R-22:** the compound tails read any token, so a name that ends with a German or Dutch head (`Vorteil`, `Nachteil`) is refused.

### Literal classification (a2)

| Literal | Class |
|---|---|
| `~` flags in `INDEX_CONCEPTS` and `SUBJECT_PREPOSITIONS` | safety-bound (collision with another language; tied to the stoplist by test) |
| `_COMPOUND_LANGUAGES`, `_MIN_COMPOUND_TAIL = 4`, `_MIN_COMPOUND_STEM = 3` | safety-bound (documented over-block tradeoff) |
| new table forms and corrections | safety-bound, open list |
| `_COLLISION_STOPLIST`, `_COLLISION_NAMES`, row and residual tables in tests | test-only |

### Checks (a2)

| Check | Result |
|---|---|
| `ruff format --check` (gate, heads, both test files) | `4 files already formatted` |
| `ruff check` (same files) | `All checks passed!` |
| `mypy` gate and heads | `Success: no issues found in 2 source files` (the test file has no error of its own; the 164 printed come from 8 older files) |
| Slot limiter, `-n 2`: `test_generation_index_heads` | 352 passed |
| `test_generation_keyword_gate`, `_number_sense`, `_retrieval_attacks` | 663 passed (one `Still Two` row in `test_generation_number_sense` became `Stills Two`) |
| `test_generation_retrieval*` (4 files), `test_image_generation`, `test_generation_references` | 470 passed |
| Explore profile, once (`index_heads`, `number_sense`, `image_generation_fix_round`, `_followup`) | 792 passed, 1 failed: `test_logger_redacts_auth_header[False]` raised `deadline_exceeded` under load (a transport timing test unrelated to the veto); it passed on a rerun alone (2 passed). Not diagnosed further |
| Mutants on a copied allowlist tree (`.tmp/h2/mut`), 11 | all killed: M1 marked preposition matches skeleton, M2 marked head falls through to skeleton, M3 flag ignored, M4 stem minimum 1, M5 English tails allowed, M6 pair reach not widened, M7 fr compounds (a tail-language assertion was added to kill it), M8 transliteration of flagged marked dropped, M9 `vom` dropped, M10 `kỳ` dropped, M11 `band` unflagged |

### not_run

Full suite (CI is canonical), a native-speaker check beyond the two reviewers (the new forms `zahl`, `volet`, `cảnh quay`, `cú máy`, `tùy chọn`, `bản in`, `uji coba` are the reviewers' suggestions and my reading), ruff and mypy repeats, any live or GPU test (none apply).

### Handoff (a2)

- **Current status:** implemented and self-reviewed on the single-pass checklist; `git add` pending for the PM. Files: `src/image_correction/generation_index_heads.py`, `generation_keyword_gate.py`, `tests/unit/test_generation_index_heads.py`, `tests/unit/test_generation_number_sense.py` (one row), this file.
- **What the next agent must do:** one fresh reviewer on the delta: probe the stoplist for omissions (the invariant is only as strong as the list), unflagged table forms that equal common words of a covered language, compound over-blocks on German or Dutch names; the PM decides R-20 (`Foto de X`) with the user and updates docs and notes at acceptance.
- **What must not be repeated:** fixing one colliding word at a time; the class is "global skeleton against another language", closed by the marked-exact rule, the `~` flag and the stoplist test.

## Attempt 3 (Sonnet 5.5, medium): F1-F5 of `R3_R239_HARDEN_A2_REVIEW_CLAUDE.md`

- **F1:** `_index_head` marked branch tries `_EXACT_COMPOUND_TAILS | _COMPOUND_TAILS` (a marked stem plus a plain tail is a compound); the marked-variant test has the same exemption. All 15 review rows refused (tests `test_harden_a3_*`).
- **F2:** `ß` is a mark (`_casefold` keeps it, `_marked` counts it), so the flagged `maß~ | maße~` match `Maß`, `Maße`, `Schuhmaß` as written (compound tails of 3 letters are kept when they contain `ß`). Swiss `ss` spellings of umlaut forms (`Grösse`) are added as exact forms. `maß~` adds no `mass` skeleton, so `Mass Acht` stays admitted (R-19).
- **F3:** table-side only (PM review): `_tone_spellings` registers both tone placements of `oa/oe/uy` (not after `q`) for Vietnamese table forms, pairs and prepositions; `_fold` does not rewrite prompt text, so `poésie`, `Zoé`, `huésped` fold unchanged (tested). `tuỳ`/`tùy`, `hoà`/`hòa`, `thuý`/`thúy` match either way.
- **F4:** tests pin `Hutnummer` (stem 3) refused, `vì đủ` admitted, `vi du`/`ban in` refused.
- **F5:** R-13 and R-19 text updated to observed behaviour.
- **Literals:** `_TONE_ON_FIRST`/`_TONE_ON_SECOND` (safety-bound, orthography), `ß` handling (safety-bound). No setting.
- **Checks:** delta tests (`index_heads`, `keyword_gate`, `number_sense`, `retrieval_attacks`, `retrieval`, `image_generation`, `-n 2`, slot limiter): 1284 passed before the last test addition; `test_generation_index_heads` 392 passed after it. `ruff format --check src tests`: `652 files already formatted`; `ruff check` clean on changed files; mypy on the gate: `Success: no issues found in 1 source file`.
- **Mutants (copied tree, `test_generation_index_heads`):** 7; killed: drop union (12 failed), drop `ß` mark (3), drop `ß` tail exemption (1), drop Swiss ss exact (3), drop umlaut guard (5), drop `(?<!q)` after adding `tone_normaliser_keeps_other_words` (3). The first run of the `(?<!q)` mutant survived and caused that new test.
- **not_run:** full suite (CI), mypy on tests, live/GPU.
- **Rework checks:** 4 gate test files 1057 passed (`-n 2`); ruff/mypy clean. Mutants: drop `vi` tone registration (killed by new `_form_keys` test), widen tone regex (2 failed), pairs without tone spellings (2 failed). The first mutant survived until that test was added.
