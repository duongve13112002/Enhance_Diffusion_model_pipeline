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
| R-10 (open list) | Unlisted index nouns: `Model Two`, `Mark Two`, `Rank Two`, `Lesson Two`, `Game Two`, `Disc Two`, `Album Two`, `Track Two`, `Screen Two`, `Camera Two`, `Angle Two`, `Look Two`, `Style Two`, `Mode Two`, `Grade Two`, `Class Two`, `Wave Two`, `Module Two`, `Unit Two`; foreign `Modelo Dos`, `Clase Dos`, `Série Deux`, `Modell Zwei`, `Klasse Zwei`, `Model Twee`, `Seri Dua`, `Phiên Hai`. Closed here: `Episode`, `Season`, `Volume`, `Act`, `Tier`, `Size`, `Measure`, `Series`, `Edition`, `Chapter`, `Part` in all 8 languages. A head more than 4 words away is also admitted | accepted; the effect is a wrong roster subject |
| R-13 (new) | Unaccented Vietnamese spellings of marked single-word heads that are also names: `Chuong Hai`, `Tap Hai`, `Mua Hai` (marked heads match exactly by design; the unaccented skeleton of `số mẫu bước cảnh lượt mục loại` is a head) | accepted |
| R-14 (observation, not changed) | Italian `due`, `cinque` and other cardinals missing from `_CARDINAL_WORDS` are not number tokens at all, so the waiver never applies to them; the lists mirror `auto_reference_safety` | pre-existing, out of scope |

### Measured over-blocks of this change (fail closed)

Compared with `33120ba` on the veto alone. After the a2 preposition stop (below) only the colon rows remain:

| Prompt | Before | Now | Cause |
|---|---|---|---|
| `Henry VIII: a king.`, `Rocky Two: the sequel.`, `Vẽ chị Hai: dễ thương.` | admitted | refused (R-15, PM decision: stays refused) | the colon no longer closes a name (F1) |
| `A photo of Henry VIII.`, `A photograph of Henry VIII.`, `A page about Henry VIII.`, `A frame of Toy Story Two.` | admitted | admitted again (a2) | preposition stop |

## Attempt 2: preposition stop (PM decision, pending user review)

Rule: the reach of **image nouns and weak nouns** (not index heads, markers or two-word heads) stops at the nearest subject preposition that has at least one word between it and the number. `_head_scope` returns `(low, high, run)`; `_reference_noun` reads `words[run:high]`, `_index_word` and the pairs read the full reach. One table, `SUBJECT_PREPOSITIONS` in `generation_index_heads.py`, one required entry per covered language: en `of about showing featuring with`, vi `về của với cho`, es `de sobre con`, de `von über mit`, fr `de du des sur avec`, it `di del della su con`, nl `van over met`, id `dari tentang dengan`. Skeleton match, except marked Vietnamese words (exact: `về` stops, unaccented `ve` does not).

Guards kept: `Photo Two of Henry` (no preposition before the number), `Photo Number Two`, `photo of Take Two` / `Chapter Two` (index head after the preposition), `sample of Henry VIII` (`sample`, `example`, `version`... are also index heads, so they keep refusing), `A photo of Two` (a preposition adjacent to the number does not stop, and a preposition is never a name head in N2), ordinals by their own rules.

| Check | Result |
|---|---|
| Table pin + stop test, 8 languages x nouns x prepositions (written and folded), each with a no-preposition control | passed |
| Reviewed rows (`A photo of Henry VIII.`, `A page about Henry VIII.`, `Ảnh của anh Hai.`, 7 refusals) and trusted-ledger rows (`A photo of Henry VIII.`, `A page about Henry VIII.` admitted; `Photo Two of Henry` refused) | passed |
| New property (language x noun x preposition x 0-2 modifiers x number x closer): stop admits, bare noun refuses, index head refuses; `--hypothesis-profile=explore` | 2000 examples passed; the a1 property also passed in explore |
| Delta files `test_generation_index_heads`, `_number_sense`, `_keyword_gate`, `_retrieval_attacks` (`-n 2`) | all passed |
| ruff format/check, mypy (gate, heads) | clean |
| Mutants P1 (no stop), P2 (index words stopped too), P3 (table word dropped) | all killed |

New residuals (what is admitted when the ledger errs): **R-16** `A photo of the Two.`-like article forms are refused (the article is not a stop), but `Photo of a Henry VIII.` and `A photo con Henry VIII.` are admitted. **R-17** `con` (es, it) is also the Vietnamese classifier, so `ảnh con mèo Hai`-like text stops the noun's reach at `con`. **R-18** `de`, `van`, `met`, `over`, `su`, `di`, `con` and `cho` match in any language (the gate lists are language-agnostic), so a name word equal to one of them is never read as a name head. Unaccented Vietnamese prepositions never stop (fail closed).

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
