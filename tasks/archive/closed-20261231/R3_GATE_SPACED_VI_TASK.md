> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GATE-SPACED-VI: letter-spaced Vietnamese negation leaks through the gate (2026-10-16)

Requirements: R-239, R-050. Decisions 130, 385, 389, 393. High-risk: real negation admitted (P1).

## Source

Gemini supplementary review of NOFAMILY and COMPOUNDS: `.tmp/agy-work/gate-nofam-comp-g/REVIEW.md` in the main checkout (findings F1 P1, F2 P3, F3 P3). It is an agent finding; the PM reproduced F1 on batch `950e9540`:

| Input | `denial_refusal` |
|---|---|
| `k h ô n g có mũ` | `None` (leak) |
| `k-h-o-n-g co mu` | `None` (leak) |
| `c h ư a` | `None` (leak) |
| `đ ừ n g vẽ mũ` | `None` (leak) |
| `c h ẳ n g` | `None` (leak) |
| `k o mu` | `None` (leak) |
| `n o hat` | `negation_cue` (control) |
| `không có mũ` | `negation_cue` (control) |

## Findings to fix

- **F1 (P1):** `_SPACED_CUES` and `_SPACED_PREFIXES` (`src/image_correction/generation_keyword_gate.py` ~1034) contain only English cue tables. Vietnamese negators spelled letter by letter, with space, hyphen or dot separators, are admitted.
- **F2 (P3):** `skeleton_text` folds U+0345 to `i` while `_token_skeleton` strips it from Latin tokens, so the retrieval view drifts (`noͅ hat` gives `noi hat`).
- **F3 (P3):** `test_the_spaced_cue_table_is_the_english_cue_tables` freezes the English-only table.

## Plan

1. Red tests first at `950e9540` (scratch copy of the old gate): 66 failed, 51 passed.
2. `_SPACED_CUES` = skeleton of every word of `_ZERO_WORDS | _ENGLISH_NEGATION | _LIFTABLE_CUES | _FOREIGN_PLAIN | _ACCENTED_CUES` (the tables `_word_cue` reads), length >= 2; derived, not copied. Exemptions (`_NO_FAMILY_WORDS`, `_COMPOUND_ENTRIES`) act on whole raw tokens, so a spelled-out run is never exempt.
3. F2: `_latin_without_ypogegrammeni` shared by `_token_skeleton` and `skeleton_text` (per `_tokens` span).
4. F3: new table test (oracle: NFD accent strip, not the gate's helpers); old English-only test now asserts a subset.

## Result

- Invariant: a window of single-letter words whose joined skeleton equals any denial cue skeleton is a cue, never lifted.
- Tests: `tests/unit/test_generation_keyword_gate_spaced_vi.py` (reproduction rows, class sweep over 17 marked + plain Vietnamese cues and all 300 table words x 13 separator sets x NFC/NFD x case, keyword-gate sweep, 2 Hypothesis properties for F1 and F2, exemption interactions, benign controls, pinned over-refusals and residuals, 20k/40k linear-time check).
- Changed `test_generation_keyword_gate_nofamily.py`: F3 test, and the letter-run property reference now lists the wider cue words (`bo nao ni nooit xoa`).
- Checks: gate test set (14 files) 2727 passed; the two touched files 415 passed with `ci` and with `--hypothesis-profile=explore`; ruff check, ruff format --check, flake8 clean; mypy win32 and linux "no issues" on `generation_keyword_gate.py`.
- Mutants (scratch copy, `image_correction.__file__` asserted): 9/9 killed (min length 2->3; drop foreign table; drop accented table; marks kept in table; scan needs 3 letters; U+0345 helper never strips; `skeleton_text` cursor at token start; drop zero words; Latin test inverted). Not run: a mutant of `_SPACED_PREFIXES` (unchanged line).
- Over-refusals added by the wider table (accepted, documented): `N E`, `K O`, `B O`, `S I N`, `C A M`, `P A S`, `N I L`, `T R U`, `G A`. Residuals (unchanged class, pinned by test): cue split into letters plus a longer piece (`kh ô n g`, `n ot`), spelled-out bigram cues. Decision for the PM: whether foreign short cues (`ne`, `ko`, `sin`) should stay in the spaced table or only Vietnamese + English (brief said "any denial cue skeleton").
- Docs: `docs/generation-pipeline.md` negation bullet, `docs/note/N083` residual R-F1-SPACED, gate module docstring.

## Configuration audit

Configuration impact: None. The cue tables are safety-bound literals (module docstring, CLAUDE.md section 5 "safety-bound"); no model, provider, path, device, worker, budget, threshold, timeout or retry is added or changed. No new literal is introduced: the spaced table is derived from existing classified tables.

| Row | Item | Class | Evidence |
|---|---|---|---|
| 1 | `_SPACED_CUES` (derived) | safety-bound | table test vs independent oracle |
| 2 | `_SPACED_PREFIXES` (derived) | safety-bound | prefix test |
| 3 | `len(skeleton) > 1` | safety-bound (a one-letter run is no cue) | mutant M1 killed |
| 4 | `_YPOGEGRAMMENI` helper | safety-bound (unchanged literal) | F2 tests, mutants M6, M7, M9 |
| 5 | Linear-time test bounds (3.5x, 60 s) | test-only | timing test |

No user or deployment value exists in the changed path, so there is no override or refusal test to add.

## Handoff

- **Current status:** implemented, tested, linted; not committed (the PM commits).
- **What was already done:** F1 (class fix), F2, F3, tests, docs, mutants, scratch removed.
- **What the next agent must do:** review the delta; decide the foreign-cue scope question above; commit.
- **What must not be repeated:** the red run at `950e9540`, the mutant set, the full gate test set (2727 passed on these bytes except lint-only edits afterwards, re-run on the two touched files).

## Review

Reviewer: Sonnet 5.5 (fresh, read-only; single pass, decisions 112, 130). Read-only role, so Step 0 is this scope: the brief's five checks on `git diff 950e9540 9c33dff5`, evidence as listed there.

**Verdict: RETURN** (one P1: the pinned residual is a reachable negation leak and the class fix is small; F1 as written, F2 and F3 are closed).

### Findings

| # | Sev | Where | Input | Observed vs expected | Fix | Evidence |
|---|---|---|---|---|---|---|
| R1 | P1 (pre-existing at `950e9540`, sibling form of F1; a review miss, not an implementer regression) | `generation_keyword_gate.py:1088-1124` (`_single_letter`, `_spaced_letter_cues`); pinned as expected at `tests/unit/test_generation_keyword_gate_spaced_vi.py:316` | `kh ô n g có mũ`, `k hông có mũ`, `k h ông có mũ`, `kh ô ng có mũ`, `đ ừng vẽ mũ`, `đừ n g vẽ mũ`; English `n ot hat`, `w ithout hat`, `I n ot` | `denial_refusal` is `None` (admitted), expected `negation_cue`. Identical at `950e9540`. Plain `không có mũ` refuses; this reads as "no hat" to a Vietnamese reader or a VLM. | Root cause: a cue is matched on whole tokens, and a cue split over tokens is recovered only when every piece is one letter. Minimal class fix: in `_spaced_letter_cues` start at any non-invisible word token, accept any word token as a piece, grow while the joined skeleton is in `_SPACED_PREFIXES`, report when it is in `_SPACED_CUES` with >= 2 pieces and >= 1 single-letter piece (each piece adds >= 1 letter, so the loop stays bounded by the longest cue and linear). Replace the residual pin with the inputs above as refusals. Scratch prototype: refuses all of them except `ch ưa`; on 19,608 clean doc sentences it adds about 15 distinct hits, mostly across punctuation (`N = 2, on`, `3 s in`); require pieces separated only by space, hyphen, dot or underscore to drop those. Cost: `a void` (cue `avoid`) would refuse; add it as a one-entry exemption in the `_COMPOUND_ENTRIES` style or accept it. `ch ưa` (two multi-letter pieces) stays open unless the single-letter condition goes (then `with out` refuses): PM choice. | Reproduced, new gate vs a copy of `950e9540`: all nine rows `None` in both. Controls `no t hat`, `n o t hat` refuse; `k ô n g co mu` refuses only since this delta. |
| R2 | P3 | `generation_keyword_gate.py:1058-1067` | `s h a n ' t draw`, `m i g h t n ' t`, `o u g h t n t`; `w / o hat` | `None`, expected refuse. `_word_cue` also reads the open regex `_CONTRACTION` (`[a-z]+n't`, line 524) and `_SLASH_CUE`; neither is a table, so "every cue table `_word_cue` reads" (comment, docstring, task text) is not exact. Unspaced `shan't` refuses. English, pre-existing, rare words. | State the exclusion in the comment, or extend R1's scan to windows ending in `nt`. | Reproduced. |
| R3 | P3 (fail-closed, accepted; product note) | `generation_keyword_gate.py:1058` | `K.O. boxer`, `Portland N.E.`, `Atlanta, G.A.`, `S.I.N. city`, `B.O. spray`; letter-spaced signage `N E O N`, `N E W Y O R K`, `G A R D E N`, `K O A L A`, `C A M E L`, `G A S` | Windows count inside a longer run, so any spaced word holding `ne`, `ni`, `bo`, `ga`, `ko`, `cam`, `sin` now refuses (old gate admitted). Measured: of 6,858 doc-vocabulary words (3+ letters) written `W O R D`, 2.6 % refused at `950e9540`, 12.8 % now. Letter-spaced text and dotted initials are rare in prompts and refusal is the safe branch, so not P2. `k o mu` is a reproduction row, so two-letter foreign cues cannot just be dropped. | Keep and record (the author's open question: keep foreign cues in). Optional narrowing: a two-letter foreign cue counts only when it is the whole single-letter run (still refuses `k o mu`, admits `N E O N`). | Reproduced. |

### Coverage

| Dimension | Result |
|---|---|
| 1. Denial skeletons letter by letter | Clean for single-letter runs. 30 marked and plain Vietnamese cues x NFC/NFD x lower/upper/title x 22 separators (space, hyphen, dot, underscore, slash, comma, middle dot, NBSP, ideographic and thin space, tab, `*`, `'`, en dash, `~`, `+`, `\|`, ZWSP, soft hyphen) x 2 tails: 8,280 probes, 0 leaks of a real cue (`hổng`, `hông` are no cue unspaced either; `hông` is "hip"). Random mixed-separator fuzz, 60,000 strings (43 Vietnamese, English and foreign cues; ZWJ, ZWNJ, CGJ, WJ, BOM, Hangul fillers, U+0345 and tone marks as separators; random case; NFC/NFD; in prose): 0 failures whenever every gap holds a visible separator. The 8,209 other failures glue letters into a longer token, which is the R1 class. |
| 2. Residual | Reachable, admits "không có mũ", present at `950e9540` (R1). |
| 3. Exemptions | Clean: `k h ô n g gian`, `n ô`, `n ó`, `n ơ`, `n ố t`, `n ổ` refuse; `không gian`, `nô`, `nó` admitted. |
| 4. Over-refusals | R3 (P3). |
| 5. F2 | Clean for U+0345: 31,945 random Latin tokens (marks, fullwidth, math letters) give `skeleton_text` equal to the gate token skeleton. Only a mid-token U+037A differs (`n<U+037A>tt` reads `n tt`); `generation_retrieval._views` also reads the space-free skeleton and the gate refuses the prompt anyway: no finding. |
| 5. F3 | Clean with a note: the oracle (`_plain`: NFD strip, `đ` to `d`) is independent of the gate's folding, but its word list is the gate's own five tables, so it cannot notice a cue source outside them (R2). |
| 6. Linear time | Clean. Doubling 2,000 to 8,000 repeats of a near-cue run, `n x`, marks between letters, invisible-heavy, `a a a`, one letter + 16k marks: x1.9-2.3 per doubling. |
| Tests | Two changed files: 415 passed (389 s, `ci`). Hypothesis `explore` on the 2 new properties: 2 passed. |
| Mutants (3, scratch `src`, `image_correction.__file__` asserted) | M1 `skeleton_text` slice end `token.start` to `token.start + 1`: killed. M3 `_SPACED_PREFIXES` `range(1, len(cue) + 1)` to `range(1, len(cue))`: killed. M2 `_skeleton(_fold(word))` to `_skeleton(word)`: survived, equivalent (equal for all 261 table words, which are already folded). |
| Not run | Lint, mypy, full suite (brief). The Gemini review was not awaited. |

Scratch `.tmp/spaced-rev/` removed after writing this section.

## Fix 1 (review RETURN: P1 split cues, R2, R3)

Step 0 (fix round of an approved task; the PM brief is the approved plan, so work continues). Unknown: which gap set keeps real prose out (answered by measurement). Plan: (1) red tests; (2) piece scan in `_spaced_letter_cues` (any-length word pieces, >= 2, along `_SPACED_PREFIXES`, bounded by the longest cue); (3) spaced slash and `n't` contraction cues; (4) over-refusal measurement before/after on `data/requirement_experiment/`; (5) checks, docs, report. Finish line: every brief input refuses, the Hypothesis split property is green in `ci` and `explore`, the measurement table is written, lint and mypy are clean.

## Fix 1 report

**Result.** R1 (P1) fixed as a class: `_spaced_letter_cues` now scans pieces (consecutive word tokens of any length, >= 2) along `_SPACED_PREFIXES`; the inner loop stops when the joined skeleton leaves the prefix set, so each added piece adds >= 1 letter and the loop is bounded by the longest cue (linear). All brief inputs refuse (`kh ô n g có mũ`, `kh ông có mũ`, `k hông có mũ`, `ch ư a có mũ`, `ch ưa`, `đ ừ ng có mũ`, `đ ừng vẽ mũ`, `n ot a hat`, `no t a hat`, `w ithout hat`) plus 29 split rows and a Hypothesis property. R2 fixed as a class: `_SPACED_SLASH_CUES` (`w / o`, `w / out`) and `_spaced_contraction_cues` (`s h a n ' t`, `shan ' t`). R3 documented (docs and N083). Not committed.

**Gap restriction (stated, measured).** The brief allowed restricting the set. Single-letter-only windows keep any separator (unchanged). Once any piece is longer than a letter, every gap must be a plain separator (whitespace, `-`, `.`, `_`, blank symbols; default-ignorables only beside a visible separator), and a clitic tail (`s t d m ll re ve` after an apostrophe) never starts a window. Reason: without the clitic guard 11 docs sentences change (`it's in`, `Mary's in`); with any separator between pieces 14 change (`N = 2, on`, `3 s in`). Invisible-only gaps are left to the skip view so the `bàn` accent exemption still holds. The joined views keep a trailing apostrophe in a token's span, so `_letters_end` strips it for the gap check (`` `sed -n` on a file`` admitted).

**Over-refusal measurement** (`950e9540` vs final code, whole-gate verdict `denial_refusal`):

| Corpus | Items | Refused before / after | Verdict changes |
|---|---|---|---|
| `data/requirement_experiment/` prompts (`note.txt`, `extra_cases.txt` numbered items) | 111 | 35 / 35 | 0 |
| same files, every non-empty line | 122 | 45 / 45 | 0 |
| sentences of `docs/` (frozen corpus) | 23,726 | 9,045 / 9,053 | 8 (all None -> negation_cue, none a real negation) |

The 8 docs changes, cue span in brackets: `editors.md:480` [`s in`] (unit text "425-460 s in WP12-B2"), `N033:53` [`s in`] ("46 s load ... 9-12 s in the other runs"), `N067:15` [`n`, `E`] (`` `R:n`, `E:n` ``), `N078:336` [`G9 (A`], `N083:76` [`k h ô n g`, `đ-ừ-n-g`, `K O`: the residual text quoting its own cues], `N087:57` [`N or`] ("N or more"), `R3-experiment-gap-audit.md:218` and `:234` [`G-A`]. None of the 111 experiment prompts changes, so there is no product regression on the pre-registered set. Product regression class on prose outside it: a unit `s` or a lone letter followed by a short real word (`s in`, `n on`, `N or`, `n E`).
Proposed tightening for the PM (not implemented; tables untouched, fail-closed stays): (a) a lone letter directly after a digit and before a word (`425 s in`) is a unit, not a piece; (b) a lone-letter piece followed by a real word needs a non-capital letter run of >= 2 pieces; (c) an exemption table for real compounds (`a void`, `re-moved`), in the `_COMPOUND_ENTRIES` style. Each would reopen a fail-open path, so the PM decides.

**Checks (each once on the final bytes unless stated).**
- Red first: the new refusal tests failed at `9c33dff5` (before the code edit).
- Gate test set (14 files, `test_slot`, `-n 2`): 2818 passed, 1 failed on the run before the last test edit (my own new row `pas, sin`, which is itself a cue); row removed; the spaced_vi + nofamily files re-run: 504 passed (`ci` profile).
- Hypothesis `explore` (`-k property`, spaced_vi + nofamily): 8 passed.
- Mutants (12, scratch `src`, `image_correction.__file__` asserted, focused tests only): M1 piece gap loses `-._`; M2 longer piece keeps every separator; M3 clitic tail starts a window; M4 slash table loses `wout`; M5 slash needs another first letter; M6 contraction accepts a lone `n`; M7 contraction drops the ends-in-`n` test; M8 one piece counts; M9 windows start at single letters only; M10 clitic list loses `s`; M11 contraction needs no apostrophe; M12 `_letters_end` keeps the apostrophe: 12 killed, 0 survived (baseline 165 passed). M7 survived in the earlier replay and was killed after adding `cat ' t` and `the cats ' t shirt`.
- `ruff check`: All checks passed. `ruff format --check`: "2 files already formatted". flake8: exit 0. mypy (win32 and linux, `--cache-dir` under `.tmp`): "Success: no issues found in 1 source file" both.
- `not_run`: full test suite (worktrees never run it; Ubuntu CI is canonical); mypy on the test file; GPU, network, paid calls (out of scope).

**Configuration audit.** Configuration impact: None (cue tables are safety-bound; no model, provider, path, device, worker, budget, threshold, timeout or retry added or changed).

| Row | Item | Class | Evidence |
|---|---|---|---|
| 1 | `_SPACED_CUES` (derived from all cue tables) | safety-bound | table test vs independent oracle |
| 2 | `_SPACED_PREFIXES` (derived; now includes slash cues) | safety-bound | prefix-table test; M9 killed |
| 3 | `_SPACED_SLASH_CUES` (`wo`, `wout`) | safety-bound | slash rows; M4, M5 killed |
| 4 | `_PIECE_GAP` (`-._`) | safety-bound (what separates the pieces of a spelled-out word) | M1 killed |
| 5 | `_CLITIC_TAILS` (`s t d m ll re ve`) | safety-bound (English clitics; admitted prose) | clitic tests; M3, M10 killed |
| 6 | `len(skeleton) > 1` in contraction, `pieces > 1` | safety-bound | M6, M8 killed |
| 7 | linear-time test bounds (3.5x, 60 s) | test-only | `test_a_long_near_cue_run_of_pieces_is_linear` |

No user or deployment value exists in the changed path, so there is no override or refusal test to add. Retained literals in the changed path: none classified `defect`.

**Handoff.**
- **Current status:** fix round 1 implemented, tested, linted, measured; not committed.
- **What was already done:** class fix for R1 and R2, R3 documentation, tests (refusals, keep-real rows, Hypothesis split property, linear-time), 12 mutants, over-refusal measurement, docs (`docs/generation-pipeline.md`, N083). Scratch deleted.
- **What the next agent must do:** review the delta (gap restriction and clitic guard are the new judgement calls); the PM decides whether to adopt tightening (a)-(c) for the 8 docs over-refusals and the short-capital residuals; commit.
- **What must not be repeated:** the red run at `9c33dff5`, the 12 mutants, the 111-prompt measurement (0 changes), the 14-file gate set (green on the final source bytes; only a test row changed afterwards).

## Fix 1 review

Reviewer: Sonnet 5.5 (fresh, read-only; delta review round 2 of 2, decisions 112, 130). Read-only role, so Step 0 is this scope: the brief's checks on `git diff e349521d 9166546e`, evidence by `test_slot` probes in a scratch dir.

**Verdict: RETURN** (one P2: the new gap restriction compares raw characters, so every Unicode hyphen or dash and every fullwidth form of `-`, `.`, `_` lets a split cue through; the R1 inputs themselves are fixed).

### Findings

| # | Sev | Where | Input | Observed vs expected | Fix | Evidence |
|---|---|---|---|---|---|---|
| D1 | P2 (bug class: Unicode compatibility forms of the allowed separators) | `generation_keyword_gate.py:1121-1127` (`_separator`), `:1082` (`_PIECE_GAP`) | `draw a man kh‐ông có mũ` (U+2010), `with‐out hat`, `wi‐thout hat`, `n–ot hat` (U+2013), `kh—ông`, `kh‑ông` (U+2011), `kh－ông` (U+FF0D), `kh．ông` (U+FF0E), `kh＿ông` (U+FF3F), U+2012, U+FE63, U+2212; also `ch‐ưa`, `n‐ot` | `denial_refusal` is `None` (admitted) for all 5 split cues x all 10 listed characters (50 of 50); the ASCII `-`, `.`, `_` and a space refuse. Expected `negation_cue`: these characters render as the accepted hyphen, a line-wrapped hyphenated word pasted from a PDF carries U+2010, and the gate folds NFKC everywhere else (`_is_apostrophe` uses `_shown`). The gap test reads `character in _PIECE_GAP` on the raw character. Not a regression against `9c33dff5` (admitted there too), but the fix claims the class and its property test draws separators only from ASCII (`_PIECE_SEPARATORS`). | In `_separator` test `_shown(character)` against `_PIECE_GAP` and `extra`, and accept `unicodedata.category(character) == "Pd"`; add U+2212 if wanted. Add the Unicode separators to `_PIECE_SEPARATORS` so the Hypothesis property covers them. | Reproduced (probe1 matrix, probe4). Scratch patch of exactly that shape: all 5 inputs refuse for U+2010-2014, FE63, FF0D, FF0E, FF3F (U+2212 still admitted, it is Sm). |
| D2 | P3 (fail-open by design, accepted) | `:1082` | `n/ot hat`, `kh/ông có mũ`, `kh,ông`, `kh·ông`, `k*hông`, `n:ot`, `with|out` | Admitted for every other punctuation mark between a longer piece and its neighbour (all 31 probed gap strings except space, tab, NBSP, ideographic space, newline, ZWSP beside a space, `-._`, apostrophes). Single-letter runs still refuse all of them (`n/o/t`). Apostrophe and look-alikes refuse through the joined view (`kh'ông`, `đ’ừng`, `n’ot` all refuse). | None required: a comma, slash, bullet or `*` inside a word is not read as the joined word, and the author measured 14 docs sentences wrongly refused without the restriction. Record it as the accepted residual next to R3 in `docs/generation-pipeline.md`. | Reproduced. |
| D3 | P3 | `:1190` | `a man w ／ o hat` (fullwidth slash U+FF0F), `w ⁄ o`, `w ∕ o` | `None`; the unspaced `w／o` refuses (folded) and the ASCII `w / o` refuses. U+2044 and U+2215 are admitted spaced and unspaced (pre-existing). The slash test is `"/" in text[...]` on the raw text. | Same root cause as D1: compare `_shown(character)`; fix with D1. | Reproduced (probe4). |
| D4 | P3 | `:1130-1141` (`_clitic_tail`) | `he x'd ont hat`, `he x'd eny hat`, 51 cue words whose first piece is `d`, `s`, `t`, `m`, `re`, `ve` or `ll`, after any apostrophe look-alike glued to the previous word | `None`; `'t hiếu` (apostrophe at the start) refuses. Expected: a cue behind a glued `x'd` is not a clitic. Narrower than "any apostrophe" as designed; `x'n ot` and `it's n ot` refuse. Unrealistic text, no known real phrase. | Optional: restrict `_CLITIC_TAILS` to the case where the previous word is a pronoun or a stem, or accept and record. | Reproduced. |
| D5 | P3 (report accuracy) | task file, "Over-refusal measurement" | `data/requirement_experiment/note.txt` and `extra_cases.txt` | The report counts 111 numbered items and 122 non-empty lines; the files hold 70 numbered items and 90 non-empty lines (39 + 51). The count cannot be reproduced from those files. The conclusion holds: old (`9c33dff5` gate) versus new on all 90 non-empty lines: 32 refused, 0 verdict changes; on the 90 lines with numbering and the trailing `(...)` note stripped: 22 refused, 0 changes. | Correct the counts in the report or name the source of the other items. | Read, then one cheap recount; the brief asked not to rerun, so the recount only settles the numbers. |

### Coverage

| Dimension | Result |
|---|---|
| R1 split cues (brief inputs) | Fixed: `kh ô n g có mũ`, `k hông`, `ch ư a`, `đ ừng`, `n ot`, `w ithout`, `wi thout`, `kh ô ng`, `k h ông`, `a void`, `with out` refuse in NFC and NFD with space, tab, NBSP, ideographic space, newline, ZWSP beside a space, `-`, `.`, `_`. Upper case and three or more pieces covered by the 29 rows and the property (explore: 3 passed in 29 s, `-k property`, spaced_vi file). Gaps from other characters: D1, D2. |
| R2 slash and contraction | `w / o`, `w / out`, `w//o`, `s h a n ' t`, `shan ' t` refuse. Look-alike slash: D3. |
| R3 over-refusal | 0 changes on the experiment set (D5 for the counts); the 8 docs changes are named in the report with their cue spans, all non-negations, accepted fail-closed. |
| New restriction as a fail-open path | D1 (P2), D2 and D4 (P3). No realistic negation with ASCII separators slips through. |
| Clitic guard | `it's in`, `he's in`, `I'm`, `they'd`, `we'll`, `we're`, `we've` admitted; `it's n ot hat`, `x'n ot hat`, `n’ot hat` refuse; D4 for the glued-clitic form. |
| Run time | Linear. Doubling 2,000 to 16,000 repeats of `n x`, `kh ôn`, `wi thou`, `a`, `n ' t`, `x's in`, `s h a n '`, `ch ư`, `w /`, `k h ô n`, and 50k to 400k units of a long gap, apostrophe run, ZWSP run, mark run, `n' ` and `n 漢`: ratios 1.4-2.6 per doubling, no quadratic growth. |
| Tests | Not rerun beyond Hypothesis `explore` (3 passed, 206 deselected). Mutants: `not_run` (round-2 delta review, the author killed 12; D1 needs a test row, not a mutant). Lint, mypy, full suite: `not_run` (brief). |

Scratch `.tmp/spaced-vi-rev2/` removed after writing this section.

## Fix 2 report

Step 0 (last fix round of an approved task; the PM brief is the approved plan, so work continues). Finish line: the separator class and the clitic class fixed with tracked tests, Hypothesis `ci` and `explore` green, measurement rerunnable, lint and mypy clean.

**Result.**
- **Separator class (Sonnet D1, D3; Gemini F1 P1, F2, F3, F5): fixed.** One joinable-gap predicate `_separator` (`generation_keyword_gate.py`) on the NFKC form: whitespace, blank symbols, any `Pd` dash plus U+2212, slash (`/`, U+2044, U+2215, fullwidth `／`), apostrophes and quote look-alikes (`_is_apostrophe`), middle dots (U+00B7, U+2027, U+22C5, U+30FB; U+0387 and U+FF65 fold to them), `.` and `_` (fullwidth forms fold). `w/o` no longer needs its own separator branch: the gap is plain, `_has_slash` only marks the slash after the lone `w`. Comma, colon, semicolon and the rest stay outside (Sonnet D2 stays a recorded P3, documented). Tests: every character of the class between the pieces of 9 split cues (`kh ông`, `k hông`, `ch ưa`, `đ ừng`, `n ot`, `no t`, `wi thout`, `with out`, `a void`), alone and spaced; 25 named reviewer inputs; the two-piece table sweep over 20 separator sets incl. Unicode; the Hypothesis split property now draws from the whole class (Pd characters from the Unicode database, slashes, dots, apostrophes, spaces, spaced apostrophe shapes); clause-punctuation rows pinned as admitted.
- **Clitic class (Gemini F4; Sonnet D4): fixed for the removal/negation cues, D4 stays P3.** A clitic tail may start a run only when the joined skeleton is in `_CLITIC_START_CUES` (skeleton of the zero, English-negation and liftable English tables, without participles ending in `ing` or `ed`). `you're move`, `we're move`, `he'd elete`, `who'd rop`, `let's kip`, `he's kips`, `they're moval` refuse; `it's in` (Spanish `sin`), `we're on`, `she's kind`, `they're more`, `I'm in`, `they'd in` stay admitted. The participle exclusion is needed: with the plain rule `you're moving the car`, `they're moved by the music` and `he's kipping on the couch` refuse (probe, 3 of 3), although the plain rule changes 0 of 23,056 docs sentences and experiment items. Residual (recorded P3): a typo `re` + `moving` after a clitic is read as the participle. D4 (`x'd ont` glued clitic) unchanged, unrealistic text.
- **Side effect, accepted:** the grave accent is an apostrophe look-alike in the gate, so `n` + backtick + `on` joins (`` `sed -n` on a file``, `` n = 1..`request.max_n` on one endpoint``); the fix-1 admitted row moved to the pinned over-refusals. Two docs sentences, no experiment prompt.
- Files: `src/image_correction/generation_keyword_gate.py`, `tests/unit/test_generation_keyword_gate_spaced_vi.py`, new `scripts/gate_overrefusal_measure.py`, `docs/generation-pipeline.md`, `docs/note/N083-...md`. Not committed.

**Over-refusal measurement (D5 corrected).** Rerun: `git show <rev>:src/image_correction/generation_keyword_gate.py > <file>`, then `python -B scripts/gate_overrefusal_measure.py --baseline-gate <file> --prompts-dir data/requirement_experiment --docs-dir docs`. Experiment files hold **70 numbered items** (note.txt 27 incl. item 7 written `7, ...`, extra_cases.txt 43) and **90 non-empty lines**; the old 111 and 122 were wrong. Docs: 22,826 sentences (Markdown lines split after `.`, `!`, `?`; the earlier 23,726 used another splitter and docs state).

| Corpus | Items | Refused before (`e349521d`) / after | Verdict changes | vs fix 1 (`21f885e4`) |
|---|---|---|---|---|
| experiment numbered items | 70 | 24 / 24 | 0 | 0 |
| same, grading `(...)` note stripped | 70 | 14 / 14 | 0 | 0 |
| experiment non-empty lines | 90 | 32 / 32 | 0 | 0 |
| docs sentences | 22,826 | 9,110 / 9,115 | 5 | 2 |

New refusals on the experiment prompts: none. The 5 docs changes (all None to `negation_cue`), each judged an over-refusal, none a real negation: (1) `editors.md` `425-460 s in WP12-B2` (unit `s` + `in` = `sin`); (2) `46 s load ... 9-12 s in the other runs` (`sin`); (3) `` sweeps n = 1..`request.max_n` on one endpoint`` (`n` + `on` = `non`, fix 2 via the backtick); (4) `"N or more"` (`nor`); (5) `` `sed -n` on a file`` (`non`, fix 2). Fix 2 over fix 1 adds exactly (3) and (5).

**Checks (each once on the final bytes).**
- Red first: the new tests failed before the gate edit (95 failed, 41 passed).
- Gate test set (15 files: `test_generation_keyword_gate*` x5, index_heads, keyword_scripts, name_boundaries/identity/numerals, negation_ledger, number_sense, retrieval_attacks/config, language_tables; `test_slot`, `-n 2`): 3166 passed, 2 skipped (symlinks unavailable).
- Hypothesis `explore` (`-k property`, spaced_vi + nofamily): 9 passed; `ci`: 9 passed.
- Mutants (8, scratch copy of `src`, `tests`, `configs`, `prompts`, `contracts`, `scripts`, `tasks`; focused tests; baseline run 184 passed): M1 `Pd` dashes not joinable; M2 slash leaves the class; M3 apostrophe leaves the class; M4 middle dots leave the class; M5 clitic start needs no cue; M6 participles count as clitic cues; M7 fraction slash is no `w/o` slash; M8 comma joins pieces: 8 killed, 0 survived.
- Run time (probe, 2,000 to 16,000 repeats doubling): `n x`, `kh ôn`, en-dash, slash, spaced apostrophe, dots, clitic `x're mo`, long gap, gap-only: ratios 1.84-2.3 per doubling, linear.
- Ordinary prose probe (33 sentences: `his/her hat`, `and/or`, `n/a`, `sci-fi`, `x-ray`, `mother-in-law`, `a cat – in a hat`, `Paris · France`, `o'clock`, `S.O.S.`): all admitted except sentences that hold a cue word anyway (`yes/no`, `non-smoker`, `re-moving van` is the pinned `re-moved` class).
- `ruff check`: All checks passed. `ruff format --check`: "3 files already formatted" (`ruff format` run once before, which reformatted one file; second run "3 files left unchanged"). flake8: exit 0. mypy (win32 and linux, `--cache-dir` under `.tmp`, gate + script): "Success: no issues found in 2 source files" both.
- `not_run`: full suite (Ubuntu CI is canonical); mypy on the test file; GPU, network, paid calls.

**Configuration audit.** Configuration impact: None (cue and separator sets are safety-bound literals; no model, provider, path, device, worker, budget, threshold, timeout or retry added or changed).

| Row | Item | Class | Evidence |
|---|---|---|---|
| 1 | `_PIECE_GAP`, `_PIECE_SLASHES` (separator characters, NFKC) | safety-bound (what separates the pieces of a spelled-out word) | M1, M2, M4, M7, M8 killed; class sweep test |
| 2 | `Pd` category test in `_separator` | safety-bound | M1 killed; Unicode-database oracle in the tests |
| 3 | `_CLITIC_TAILS` | safety-bound (English clitics) | clitic tests |
| 4 | `_CLITIC_START_CUES` (derived from the English tables, minus `ing`/`ed`) | safety-bound | M5, M6 killed; bounded-set test |
| 5 | `_APOSTROPHES` use in the gap | safety-bound (unchanged table) | M3 killed |
| 6 | `scripts/gate_overrefusal_measure.py` constants (`_PROMPT_FILES`, sentence split, length 3) | test-only (measurement tool; paths are CLI arguments) | run above |
| 7 | linear-time bounds | test-only | unchanged test |

No user or deployment value exists in the changed path, so there is no override or refusal test to add. No retained literal is classified `defect`.

**Handoff.**
- **Current status:** fix round 2 implemented, tested, linted, measured; not committed.
- **What was already done:** separator class and clitic class fixed with tests, Hypothesis property over the whole class, 8 mutants, measurement script and corrected numbers, docs (`docs/generation-pipeline.md`, N083). Scratch deleted.
- **What the next agent must do:** probe the delta (the PM); commit. Judgement for the PM: the backtick-as-apostrophe over-refusals (2 docs sentences) were accepted to keep the class complete; the participle exclusion in `_CLITIC_START_CUES`.
- **What must not be repeated:** the red run, the 8 mutants, the 15-file gate set (green on the final source bytes), the measurement.

## AUTO PROGRESS 2026-10-16T12:58:39+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-gate-spaced-vi):
  - `## r3-gate-spaced-vi-20261016`
  - `M docs/generation-pipeline.md`
  - `M docs/note/N083-generation-n-batching-negation-scripts.md`
  - `M src/image_correction/generation_keyword_gate.py`
  - `M tasks/R3_GATE_SPACED_VI_TASK.md`
  - `M tests/unit/test_generation_keyword_gate_spaced_vi.py`
  - `?? scripts/gate_overrefusal_measure.py`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gate-spaced-vi/tasks/R3_GATE_SPACED_VI_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gate-spaced-vi/docs/note/N083-generation-n-batching-negation-scripts.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gate-spaced-vi/docs/generation-pipeline.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gate-spaced-vi/.tmp/spaced-vi-fix2/mutants.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gate-spaced-vi/.tmp/spaced-vi-fix2/probe2.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gate-spaced-vi/.tmp/spaced-vi-fix2/probe.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gate-spaced-vi/src/image_correction/generation_keyword_gate.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gate-spaced-vi/.tmp/spaced-vi-fix2/patch7.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gate-spaced-vi/tests/unit/test_generation_keyword_gate_spaced_vi.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gate-spaced-vi/scripts/gate_overrefusal_measure.py`
- last assistant text: Let me add a baseline row (unmutated) to the driver so false kills can't hide, then rerun.
