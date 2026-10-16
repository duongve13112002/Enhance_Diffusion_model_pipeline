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
