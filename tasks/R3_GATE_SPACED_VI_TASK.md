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
