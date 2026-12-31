> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GATE-NOFAMILY: marked `no`/`not` syllables and the letter-spacing hole (2026-10-16)

Brief: `.tmp/pm-state/briefs/gate-nofamily.full.md` (main checkout). Pre-mortem: `.tmp/premortem/gate-385.md` (main checkout). Requirements: R-239, R-050, R-261. Decisions 130, 282g, 385, 389. Responsible role: Sonnet implementer (`claude-sonnet-5-5`); reasoning effort not set by the brief, not claimed. High-risk (negation, evasion).

## Step 0 (settled by the PM in the brief; logged, decisions 385/389)

PM decisions:

1. Closed list of real Vietnamese words freed from the `no`/`not` reading: `nô`, `nốt`, `nơ`, `nó`, `nở`, `nổ`, `nợ` (from `nô lệ`, `nốt nhạc`, `cái nơ` and the four named words). Matched per word on the raw token after NFC and case folding, never NFKC, and only when no default-ignorable character sits inside the token (tightened in fix round 1; round 0 read the NFKC folded form). Not every marked spelling. `nỗ`, `nò`, `nõ`, `nỏ`, `nọ`, `nôt`, `nót` stay refused.
2. Known residual, pinned by a test: after the change `nó hat`, `nơ hat`, `nô hat` have no gate detector.
3. Letter-spacing hole (pre-mortem C.4): single-letter runs that join to a never-lifted English cue refuse fail-closed, across spaces, hyphens, dots and zero-width characters; benign single letters (`a`, `I`, `x`) keep working.

Plan (5 lines):

1. Tracked red tests first in `tests/unit/test_generation_keyword_gate_nofamily.py` (A.3 candidates, C.4 cases, A.4 Hypothesis properties, drift/table tests).
2. Run them against unchanged code and record which fail.
3. Implement in `generation_keyword_gate.py`: `_NO_FAMILY_WORDS` literal + token-local predicate placed after the zero-word and contraction checks, and a window scan over single-letter runs in `denial_cues`.
4. Update the old tests (`test_generation_keyword_gate.py:156`, `test_generation_number_sense.py:530` comment, accent file `:189`, `:381`, `:299`) with old -> new, no deletion; docs once.
5. Focused slot run, ruff, ruff format --check, flake8, mypy (win32, linux), 3-10 mutants on a scratch copy, Configuration audit.

Finish line: see the brief (new tests and properties green, listed test files green, linters clean once, mutants, audit, four labels).

## Result

Changes (`src/image_correction/generation_keyword_gate.py`): `_NO_FAMILY_WORDS` (closed list), `_no_family_exempt` (round 0: match on the token's NFKC folded form; fix round 1: raw token after NFC + casefold, none inside, placed in `_word_cue` after the zero-word check and beside the contraction check), `_SPACED_CUES`/`_SPACED_PREFIXES`, `_single_letter`, `_spaced_letter_cues` (called per view in `denial_cues`; every window of 2+ single-letter tokens, also inside a longer run, joined on the ASCII skeleton, looked up in the zero, never-lifted and liftable English tables; key `None`, never lifted; linear, a window stops when no cue starts with it). Docs once: gate docstring, `docs/generation-pipeline.md` negation bullet, `tasks/R3_VOCAB_WIDEN_TASK.md` row.

PM-visible choices and measured corrections:

- The window scan covers all three English tables, not only `no/not/non/ban/without` of the brief (same class, fail-closed). Cost: acronym runs such as `N.O.T.A.` or `U R B A N` refuse (P3 over-refusal).
- Windows inside a longer run refuse (`a n o hat`, `x n-o-t`), so the article does not hide a cue.
- Over-refusal: `n<ZWSP>ô`, `n<SHY>ô`, `n ô` refuse (split view reads two letters that join to `no`). Pinned.
- Pre-mortem rows measured wrong: Greek nu reads as `v`, Cyrillic en as `h`, Armenian oh as nothing, so `νô`, `нô`, `nօ` were never `no` cues (baseline admits; the script gate refuses them on the keyword path). `nóò` has skeleton `noo`, no cue. Tests pin the measured behaviour.
- Residual (pinned, decision 385): `nó hat`, `nơ hat`, `nô hat`, `nốt hat`, `nở hat` have no gate detector; `nó` stays `deixis` for references. `nỗ` (`nỗ lực`) is NOT on the PM list and stays refused. Not fixed: Vietnamese/foreign cues spelled letter by letter (`k h ô n g`) are out of the brief.
- Existing tests updated, none deleted (old -> new): `test_generation_keyword_gate.py` `nơ đỏ` refused -> admitted, plus `nỗ lực` refused; `test_generation_number_sense.py` `ba nó` comment reason (skeleton cue -> deixis; still excluded); accent file `test_the_core_negator_families_stay_refused` (8 texts, the seven words moved to the new file), `test_every_marked_syllable_of_the_core_negators_is_refused_except_the_closed_list`, `_CUE_WORDS`/`_EXEMPT_WORDS` of the P1 property (`nô nó nơ nốt` moved to exempt, `nỗ nò nôt` added as cues), P3 property accepts a listed word.

Checks (each run once on the final bytes unless noted):

- Red first: new file against unchanged code, 106 failed / 116 passed (letter-spacing, list, property and drift tests red). After the change: new file + accent + gate + number_sense 1305 passed; slot run of `test_generation_keyword_gate*`, `test_generation_number_sense.py`, `test_reviewed_ledger*` 2170 passed; plus scripts, negation_ledger, retrieval(+attacks, config), name_*, index_heads 1192 passed. `test_generation_keywords*` matches no file in this checkout.
- Hypothesis: `ci` profile green; `--hypothesis-profile=explore` on the 7 property tests green after one test-side fix (locality property compared spans too strictly; verdict equality kept).
- `ruff check`, `ruff format --check` ("5 files already formatted"), `flake8` clean on the 5 changed files; after a docstring-only edit the source file was re-checked (ruff, format, flake8 clean). `mypy --platform win32` and `--platform linux`: "Success: no issues found in 330 source files" each (run before that docstring-only edit).
- Mutants (scratch copy of `src tests prompts configs contracts scripts tasks` plus `pyproject.toml` for pytest settings; `PYTHONPATH` and `-o pythonpath` on the scratch `src`, `image_correction.__file__` asserted inside it; focused gate tests only; `-n 2`): M1 exemption never applies, M2 shape instead of list, M3 list loses `nốt`, M4 list gains `nỗ`, M5 scan not called, M6 spaced cues only never-lifted, M7 windows only from run start, M8 multi-letter word does not break a run, M9 spaced cue liftable by skeleton: all killed. M10 exemption before the zero-word check: survived, **equivalent** (every listed word has skeleton `no`/`not`, never a zero word).
- Platform parity: Vietnamese literals NFC in source (a test asserts the list is NFC and equal to its own fold), NFD forms derived at run time, escapes for fullwidth and look-alike letters; the confusable sweep enumerates at run time and reports `unicodedata.unidata_version` (here 15.0.0). Windows run only; Ubuntu CI is the canonical second platform (`not_run` here).

### Configuration impact

None for deployment: no model, provider, device, path, threshold, budget, timeout or retry value is added. The only new data are gate cue tables, which are safety-bound literals by project rule (decision 282g, module docstring) and the PM-decided closed list of decision 385.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `_NO_FAMILY_WORDS` (7 words) | none: source table, not a deployment choice | exact-list test, NFC/strict-syllable/skeleton drift tests | n/a | refusal tests for every unlisted marked spelling (`test_an_unlisted_marked_spelling_of_no_or_not_stays_refused`); an override cannot exist | safety-bound (decision 385: the core negator is freed only for reviewed real words) |
| `_no_family_exempt` predicate (fix round 1: raw token after NFC + casefold, no NFKC, no default-ignorable character inside; `_Token.raw`, `_Token.split`) | none | N-P3 property (oracle without NFKC), confusable sweep, apostrophe/mark/homoglyph tests, compatibility-variant and invisible-inside tests | n/a | monkeypatched predicate raising -> `denial_refusal` raises; `NÓ`/`Nơ` admitted, fullwidth/math/circled `n` and `n<ZWSP>ốt` refused | safety-bound |
| `_SPACED_CUES`, `_SPACED_PREFIXES` | derived from the existing English tables | table-equality test | n/a | window property with an independent cue set; cue never lifted test | safety-bound |
| `_single_letter` (skeleton length 1, not mark-only), `_invisible` (empty skeleton or mark-only token is skipped, fix round 1), window minimum 2 | none | letter-run tests, benign single-letter tests, empty-skeleton and Mn/Mc/Me sweeps, decorated-letter tests | n/a | monkeypatched scan raising -> refusal path raises; linear-time test | protocol-bound (a cue word has 2+ letters; a run is single-letter tokens; a mark renders almost invisibly) |
| Test literals | none | n/a | n/a | n/a | test-only |

No retained literal is classified `configurable` or `defect`; no hidden default added.

## Handoff

- **Current status:** implementation, tests, docs and checks done in the worktree; nothing committed (PM commits). Scratch under `.tmp/gate-nofamily/` deleted.
- **What was already done:** see Result above.
- **What the next agent must do:** review the delta; COMPOUNDS is the separate next task; decide whether `nỗ` (`nỗ lực`) joins the list and whether Vietnamese cues spelled letter by letter (`k h ô n g`) need the same window scan; Ubuntu CI run is the second-platform evidence.
- **What must not be repeated:** the baseline probes (Greek nu, Cyrillic en, Armenian oh, `nóò` are no `no` cues); do not write refusal tests for them in the denial path.

## Review

Reviewer: fresh Sonnet (`claude-sonnet-5-5`, effort not set by the brief, not claimed), decision 243 (Gemini out; Gemini supplementary review follows). Read-only except this section. Scope: `git diff a1d69f85 ca29a8af`.

**Step 0 (read-only role).** Unknown: none blocking. Plan: (1) leak sweep on the seven-word exemption, (2) separator sweep on the letter-spacing scan, (3) error path and timing, (4) old-test diff, (5) audit/docs/cleanup. Finish line: findings with severity, a coverage table, a verdict.

### Verdict: RETURN (one P2 in the new scan; the fix is a few lines)

### Findings

**F1 (P2, bug class: separator-class hole in the new letter-spacing scan), `reproduced`.**
- Where: `src/image_correction/generation_keyword_gate.py:846-871` (`_single_letter`, `_spaced_letter_cues`).
- Input: `"n ̀ o hat"` (also `"w ̀ i ̀ t ̀ h ̀ o ̀ u ̀ t"`, `"b ̀ a ̀ n"`, `"n ҈ o"`). A code-point sweep of `"n {c} o hat"` found 942 Mn, 211 Mc and 10 Me characters that are admitted.
- Observed: `denial_refusal` is `None` and `keyword_refusal([t], t, gate)` is `None` (no script, control or compatibility refusal catches it). Expected: `negation_cue`, as for `"n o hat"`, `"n-o hat"`, `"n.o hat"`, `"n,o hat"`.
- Cause: a lone combining mark is its own word token with an empty skeleton. `_single_letter` is false for it, so the `break` at line 862 ends the run between `n` and `o`. The mark renders almost invisibly, so it acts as a separator, not as a letter.
- Impact: the stated claim ("refuse across spaces, hyphens, dots, zero-width characters and mixed separators") fails for the one separator class that is nearly invisible. Not a regression (the baseline admitted every spaced form), but it is a bypass of the new check.
- Minimal fix: in `_spaced_letter_cues`, skip a word token with an empty skeleton instead of breaking: `if last.kind == "word" and not last.skeleton: continue` ahead of the `_single_letter` test (the joined string stays unchanged). Checked with a pre-filter on the real tokens (scratch probe): the scan then finds the cue for all four inputs above and still admits `"hat ̀ hat"`. Add a parametrized test over Mn/Mc/Me separators, and a mark-only token to the window property alphabet (`test_generation_keyword_gate_nofamily.py:667`).

**F2 (P3, test gap), `reproduced` by a surviving mutant.**
- Mutant MA: `_single_letter` uses `len(token.folded) == 1` instead of `len(token.skeleton) == 1`. 1093 focused tests passed (survived). The real code refuses `"n o̷"`, `"n̷ o̷ t"` and `"n ọ̈ hat"` (a decorated letter has folded length 2, skeleton length 1); no test covers a decorated letter in a run. Fix: add two or three such texts to `test_a_letter_spaced_english_cue_refuses`.

**F3 (P3, assertion moved), `reasoned`.**
- `test_generation_keyword_gate_accent.py` (about line 456): for a listed word the P3 property now returns before `assert folded not in gate._ACCENTED_CUES`; before the change it was asserted for every exempt token. Verified by probe: no listed word is in `_ACCENTED_CUES` or `_FOREIGN_PLAIN`, so the assertion can stay above the early return at its old strength. Decision 385 allows the seven words as exceptions, not dropping this invariant.

**F4 (P3, doc precision), `reproduced`.**
- The exemption reads the NFKC + casefold + NFC form, not an "exact NFC" spelling. At denial level `ｎô`, `𝐧ô`, `ⁿô`, `ⓝô` (compatibility variants of `n` before a listed word) and `n<ZWSP>ốt` (an invisible character inside a 3-letter listed word, which the skip-ignorables view joins) are admitted. `keyword_refusal` still refuses them (`compatibility_form` for the query text, `control_character` for raw text). No leak: each is the listed word, admitted by design. But `denial_refusal`/`denial_cues` callers without the control check (`generation_keywords.py:330,383,825`) see no cue.
- Fix: reword "exact NFC spelling" to "the folded form (NFKC, case, NFC) equals the listed word" in the `docs/generation-pipeline.md` bullet and the `_NO_FAMILY_WORDS` comment.

**F5 (P3, judgement, no action): over-refusal of the scan is acceptable fail-closed.**
- Refused: dotted initialisms or runs with adjacent cue letters (`N.O.A.A.`, `U.N.O.`, `N. O. Smith`, `F.R.E.E.`, `U R B A N`, `I n s t e a d`, an alphabet run `A B ... N O P`) and `Select N, O or P` (adjacent single letters join across commas and digits; `n 5 o` also refuses).
- Not refused (probed): `U.S.A.`, `S.O.S.`, `U.N.`, `P. O. Box`, `I O U`, `K O`, `A B C`, `Plan A and B`, `vitamin A, B, C`, `T. S. Eliot`, `J. R.`, `rock 'n' roll`, `R&B`, `Q&A`, `O'Neil`, `l'on n'a`, `I'm a cat`, `he's a dog`, `x o x o`.
- Risk on ordinary text is low. Recorded as a P3 over-refusal, which the Result section already names.

**Residual, out of scope (no finding).** Split-word forms are not joined (`n ot`, `wit hout`, `b an`; `n ot` is admitted, as in the baseline). A visible foreign-script or CJK letter between the letters (`n א o`) is admitted at denial level (the query path adds `script_mixed`; raw spans do not get it). The pinned residual `nó hat` / `nơ hat` / `nô hat` is confirmed as designed.

### Sibling forms probed (leak, main risk)

All as `denial_refusal` and `keyword_refusal` (Windows, the `.venv` Python and unidata):
- ASCII `no`, `not`, `No`, `NOT`, `no hat`, `not red`, `nỗ lực`, `nò`, `nõ`, `nọ`, `nỏ`, `nôt`, `nót`, `nơt`, `không có nón` (the `nón` syllable is admitted by R3-GATE-ACCENT, `không` refuses): refuse; only the listed words are admitted.
- NFD and NFKD of all seven, reversed mark order, uppercase and title case (`NÓ`, `Nơ`, `NỐT`): admitted only when the folded form equals a listed word; a non-composing mark order (`ó` + circumflex) refuses.
- An extra mark on a listed word (`nô` + grave becomes `nồ`: refuses); a one-character insertion at every position of every listed word, over a wide code-point range: each result is refused, is NFC-equal to a listed word, or is a different non-cue word (`nôs`, `nôa`); control and format characters are admitted at denial level only and refused by the control gate.
- Homoglyph `n`/`o` (Cyrillic, Greek, Armenian, Coptic, double-struck, fullwidth, math alphanumerics, circled, super/subscript): refuse, or are admitted only as the listed word itself (F4); mixed-script cases also refuse on the keyword path.
- `nö` refuses. Zero-width, soft hyphen and ZWJ/ZWNJ inside or after a word: `n<ZWSP>ô` refuses (scan); `n<ZWSP>ốt` is admitted at denial level (F4) and refused by the control gate.
- Glued letters (`nót`, `nơt`) refuse; telex leftovers (`nos`, `no1`, `nowf`, `nooj`) are admitted as in the baseline (their skeleton is no cue). Apostrophes: `nó't` and `n'ô` refuse; `nô'`, `'nô` and `nô-t` are admitted (the listed word plus a stray character, same as `nô hat`).
- Letter-spacing separators tried on `no`, `not`, `without`, `ban`, `none`: space, hyphen, dot, underscore, slash, backslash, middle dot, bullet, NBSP, thin/hair/narrow/ideographic space, tab, newline, CR, VT, LS, ZWSP/ZWNJ/ZWJ/WJ/SHY/LRM, comma, colon, pipe, plus, star, tilde, digit, em dash, braille blank, Hangul filler, emoji, variation selector, apostrophes, mixed `" -."` and double spaces: all refuse. Only lone combining marks pass (F1). Runs at the start, end and inside text, and long runs, refuse.
- Windows/Linux parity: the folding uses `unicodedata` and the repo's tables only; no OS-specific path, locale or casing call (`str.casefold` and `unicodedata.normalize` are locale-free). Ubuntu CI is the second platform (`not_run` here).

### Error paths and performance

- C.2: `_spaced_letter_cues` and `_no_family_exempt` have no `try`/`except`; an exception propagates out of `denial_cues`/`_denial` and `keyword_refusal` (the author's monkeypatch tests pin it). The callers in `generation_keywords.py` catch only `NegationScopeUnprovenError` and `PromptSegmentationError`. No path turns an exception into an admission. Clean.
- Timing (scratch probe, repeated patterns, Windows): `a ` x n for n = 1000 / 10000 / 100000: 0.06 / 0.61 / 6.5 s; `n o ` x n: 0.12 / 1.4 / 13 s; `w i t h o u ` x 10000 / 50000: 3.8 / 19 s. Linear (10x input, 10x time). The dominant cost is the existing four-view tokenizer (about 30 µs per character, also in the baseline), not the new scan (`denial_cues` on `n o ` x 50000: 3.3 s). No quadratic blow-up; the prefix cut keeps each window at most as long as the longest cue.

### Old-test changes

Honest: every change is logged old -> new in the test files and the Result section, and nothing is deleted. `test_generation_keyword_gate.py:156`: `nơ đỏ` refused -> admitted, plus `nỗ lực` refused (added). Accent file: the 9-text "stay refused" list becomes 8 other texts and the seven words move to the new file (admitted); `_CUE_WORDS`/`_EXEMPT_WORDS` swap four words and add `nỗ nò nôt`; the "every marked syllable" test keeps refusing everything but the list. `test_generation_number_sense.py:530`: comment only. All allowed by decision 385; the one dropped invariant is F3.

### Evidence run

- `tests/unit/test_generation_keyword_gate*.py`, `test_generation_number_sense.py`, `test_reviewed_ledger*.py` through `test_slot.py`, `-n 2`, `-o pythonpath=<worktree>/src`: **2170 passed** (142 s), the same count as the author's.
- `--hypothesis-profile=explore` on the 5 `*_property` tests of the new file: 5 passed (22 s).
- Mutants (scratch copy, `image_correction.__file__` asserted inside the scratch tree, focused gate tests, `-n 2`; scratch deleted): MA `_single_letter` on folded length: **survived** (F2). MB `_no_family_exempt` strips a trailing apostrophe: survived, **equivalent** (`_tokens.close()` already strips a trailing ASCII `'`). MC the scan joins on `folded` instead of `skeleton`: killed (2 failures, `n ο hat` and `n<ZWSP>ô`).
- Not rerun by instruction: ruff, mypy. All probes and scratch were removed from `.tmp/nofamily-review/`.

### Coverage table

| Dimension | Result |
|---|---|
| Correctness: seven-word exemption and leak hunt | Clean (no leak; F4 doc precision) |
| Letter-spacing scan: separators, runs, positions | **F1 (P2)**, F2 (P3) |
| Edge and failure paths, C.2 | Clean |
| Performance of long inputs | Clean (linear) |
| Security/secrets | n/a (none touched) |
| Evidence binding | n/a (no run records) |
| Over-refusal of the scan | F5 (P3, acceptable) |
| Old-test changes | Honest; F3 (P3) |
| Configuration audit and literal classes | Clean: `_NO_FAMILY_WORDS` safety-bound with a reason, `_SPACED_*` derived from the existing tables, no deployment value added |
| Docs (`generation-pipeline.md`, `R3_VOCAB_WIDEN_TASK.md`, gate docstring) | Match the code except the "exact NFC" wording (F4) |
| Lifecycle/cleanup | Clean: no process started, scratch deleted; `.tmp/hypothesis` and `.tmp/tests` in the worktree are ignored cache directories, left in place because their owner is not certain |
| Platform parity (Windows/Linux) | No OS-specific call; Ubuntu run `not_run` |

## Fix 1 report (PM rulings F1-F5; decisions 112, 130, 385)

Step 0: settled by the fix brief (PM rulings and finish line); no new unknown.

**Changes.** `generation_keyword_gate.py`: `_Token` gains `raw` (characters as written) and `split` (a default-ignorable character sat inside the token, set only in the skip-ignorables view); `_no_family_exempt` reads `_casefold(NFC(raw))` and refuses when `split` (F4); `_mark_only`, `_invisible`; `_single_letter` is false for a mark-only token; `_spaced_letter_cues` starts only at a single letter, skips an invisible token (empty skeleton or mark-only, any kind) and counts letters, so the span runs from the first to the last letter (F1). Docs: gate docstring and comment, `docs/generation-pipeline.md`, `R3_VOCAB_WIDEN_TASK.md` row, Step 0 / Result / audit rows above.

**F1 class sweep (bug class: a separator-like token ends a letter run).** A sweep over all Mn/Mc/Me code points between every pair of letters of `no not non ban none without zero` found one sibling the review did not list: U+0345 COMBINING GREEK YPOGEGRAMMENI folds to the letter iota (skeleton `i`), so `z ͅ e r o` still ended the run. Fixed by the mark-only test (not by skeleton alone). Other empty-skeleton tokens (Hebrew, Armenian, CJK) are skipped too: `n א o`, `n 中 o` now refuse (fail-closed over-refusal). Default-ignorable characters and variation selectors split the word, so they were already separators and refuse. A wider sweep over U+0000-2FFF, U+FE00-FFFF, tags and U+1D000-1D7FF in six forms (`n {c} o hat`, `n{c} o hat`, `n {c}o hat`, `b {c} a {c} n`, `z {c}e {c}r {c}o`, `n {c}{c} o`) admits only letters, modifier letters, symbols and numerals that fold to other skeleton letters (`n a o`), plus **U+0345 fused to the next letter** (`n ͅo hat`: the token `ͅo` has skeleton `io`). That fused form is a skeleton-fold issue of every word (`noͅ` reads `noi`), not a run separator; not fixed, **residual for the PM** (a `_skeleton` change would touch all cue words and Greek text).

**F2.** Decorated-letter texts (`n o̷`, `n̷ o̷ t`, `n ọ̈ hat`, `x n̶ o hat`, ...) added; the `len(token.folded)` mutant (MA) dies.
**F3.** `assert folded not in gate._ACCENTED_CUES` restored above the early return of the accent-file P3 property.
**F4.** Tightened as ruled: fullwidth, math-alphanumeric, circled, super/subscript `n`, fullwidth `ô`, and `n<ZWSP|ZWNJ|ZWJ|SHY|WJ>ốt`, `nố<ZWSP>t`, `n<VS16>ô`, `n<CGJ>ô` refuse in `denial_refusal` (NFC and NFD); `NÓ`, `Nơ`, `NÔ`, `NỐT`, `Nợ`, `nó<ZWSP>`, `<ZWSP>nó` stay admitted. Old -> new: `FULL_N + "ô lệ"` admitted -> refused (removed from the admitted list), `_admitted(FULL_N + word[1:])` -> `not`, `_oracle_word` drops NFKC.
**F5.** No action. Accepted fail-closed over-refusals of the review: `N.O.A.A.`, `U.N.O.`, `N. O. Smith`, `F.R.E.E.`, `U R B A N`, `I n s t e a d`, an alphabet run through `N O P`, `Select N, O or P`, `n 5 o`. New with this round: a foreign letter, CJK run or lone mark between two cue letters (`n א o`, `n 中 o`).

**Checks (each once on the final bytes unless noted).**
- Red first (tests added, source unchanged): 44 failed / 348 passed in the new + accent files (the F1 and F4 tests, the 7 spelling-form tests and the confusable-sweep oracle changed old -> new; the F2/F3 tests pass on unchanged code by design, they are mutant killers). Three U+0345 cases were added later and checked red against the intermediate code (7 sweep failures) before the mark-only guard.
- Green: new + accent files 395 passed; final slot run `test_generation_keyword_gate*.py`, `test_generation_number_sense.py`, `test_reviewed_ledger*.py` with `--hypothesis-profile=ci`, `-n 2`: **2242 passed** (161 s). `--hypothesis-profile=explore` on the 7 `property` tests (new + accent file): 7 passed.
- `ruff check` "All checks passed!", `ruff format --check` "5 files already formatted", `flake8` clean (exit 0), `mypy --platform win32` and `--platform linux`: "Success: no issues found in 330 source files" each.
- Mutants (scratch copy, `PYTHONPATH` and `-o pythonpath` on the scratch `src`, `image_correction.__file__` asserted inside it, new test file only, `-x -n 2`): MA `_single_letter` on folded length; MB mark-only test dropped; MC invisible tokens never skipped; MD `split` ignored; ME exemption on the NFKC folded form; MF no casefold; MG `split` never tracked; MH span starts one character early: **8 of 8 killed**.
- Not run: Ubuntu CI (second platform; the sweeps enumerate at run time and report `unicodedata.unidata_version`, here 15.0.0).

**Handoff.**
- **Current status:** all five rulings done in the worktree, uncommitted; scratch `.tmp/nofamily-fix1/` deleted.
- **What was already done:** F1-F5 as above, docs, audit rows, checks.
- **What the next agent must do:** re-review the delta only (the skip logic in `_spaced_letter_cues`, `_no_family_exempt`, the tokenizer `split` flag); decide on the U+0345-fused residual; run Ubuntu CI.
- **What must not be repeated:** the Mn/Mc/Me and empty-skeleton sweeps and the F4 sibling list above; the baseline probes of round 0.

## Review 2 (delta)

Reviewer: fresh Sonnet (`claude-sonnet-5-5`, effort not set by the brief, not claimed). Read-only except this section. Scope: `git diff ca29a8af 05ee8eab` (gate, new + accent tests, docs) and the two task-file sections. Last round (decision 112).

**Step 0 (read-only role).** Unknown: none blocking. Plan: (1) all-code-point separator sweep on the letter-run scan, (2) F4 matrix on the seven words, (3) benign/negation/timing regression, (4) U+0345 residual against `a1d69f85`, (5) tests, explore properties, 3 mutants. Finish line: findings, probes, verdict.

### Verdict: ACCEPT (F1-F4 fixed as classes; no finding in the changed lines; one pre-existing P2 residual, R1, outside the delta)

### Findings

**None in the delta.**

**R1 (P2, pre-existing, NOT a regression, residual for a separate small task), `reproduced`.**
- U+0345 (COMBINING GREEK YPOGEGRAMMENI, Mn) folds to the letter iota, so any cue word with U+0345 fused to a letter has a different skeleton: `noͅ hat`, `notͅ red`, `withoutͅ a hat`, `banͅ hats`, `nͅo hat`, `n ͅo hat`, `z ͅe r o` give `denial_refusal` = `None` and `keyword_refusal` = `None` (HEAD).
- Present before this task: the same inputs are admitted by the `a1d69f85` gate (scratch copy of the worktree `src` with only the gate file from `a1d69f85`; `noͅ hat`, `notͅ red`, `withoutͅ a hat`, `banͅ hats`, `nͅo hat` all `None`/`None`). The baseline sweep of `no{c} hat` and `not{c} red` over every assigned code point (1932 and 2178 admitted) finds exactly one combining mark, U+0345; everything else admitted is a letter, modifier letter or compatibility symbol that makes a different word (`noa`, `noⓐ`).
- Reachable today: yes, through `denial_refusal` and `keyword_refusal` on plain text, with one code point and no context needed. It needs a deliberate adversarial input, not natural prose.
- Grade: P2 (a negation admitted by one code point), unchanged code, so by rule 112(4) not a block for this task; also not a P0/P1 (no authorization or data loss, narrow single code point). Not a COMPOUNDS item either (it is a skeleton fold, not a compound). The author's "a `_skeleton` change would touch all cue words and Greek text" overstates the cost: a fix limited to `_skeleton` of a token that holds Latin letters (drop U+0345 there) leaves Greek text alone.
- Recommendation: a separate small task (red-first test: each cue word with U+0345 after, before and inside; Greek `ᾳ` still reads as Greek); record it in `docs/generation-pipeline.md` Residuals meanwhile (not there now).

**N1 (nit, no action).** `skipped = skipped or kind is not None` (`generation_keyword_gate.py:~741`): mutant `skipped = True` survives and is equivalent (a new token start always calls `close()`, which resets `skipped`, before it is read). The `kind is not None` is redundant.

### F1-F4 as classes (checked)

- **F1 empty-skeleton separator class.** Sweep: every assigned code point (about 150k, all categories) in seven forms (`n {c} o hat`, `n{c} o hat`, `n {c}o hat`, `b {c} a {c} n`, `z {c}e {c}r {c}o`, `n {c}{c} o`, `n{c}o hat`), `denial_refusal`: the admitted set is only Lu/Ll/Lt/Lm/Lo letters, Nl numerals, So/Sc symbols that fold to other letters (`n a o` is a different word), plus U+0345 **fused** (R1) in the three forms where it touches a letter. Every Mn, Mc, Me, Cf, Cc, Z*, P*, Sk, Sm, Nd/No code point refuses. Spot checks: other combining marks (`n ̀ o hat`, `n ̀́ o hat`, `n ⃝ o hat` Me, `n ः o hat` Mc, `n ̀ͅ o hat`), variation selectors (`n ️ o hat`, `n 󠄀 o hat`), default-ignorables (ZWSP, CGJ U+034F, Mongolian VS U+180B, Hangul filler U+3164), U+0345 as a lone token (`n ͅ o`, `z ͅ e r o`), mixed-script between letters (Hebrew, Cyrillic, Han, Thai, Arabic, chains `n ́ א o`, `n א 中 o`, `b א a א n`): all refuse.
- **F4 matrix** (seven words x 19 forms, denial/keyword). Plain, upper, title: admitted at denial. NFD/NFKD: admitted at denial (NFC of the raw token is the word), refused by `keyword_refusal` (`compatibility_form`, the query text is not NFC): no leak. Fullwidth, math, circled, superscript `n`, fullwidth word, ZWSP/ZWJ/SHY/VS16/CGJ/tag inside the token (start, middle, last position): refuse in both functions (`RR`). `<ZWSP>` before or after the whole word: admitted at denial only (by design, the control gate refuses it). `NÓ` and `Nơ`: admitted (`NÓ` is then `deixis` on the keyword path, as `nó`). `nơ đỏ`, `NƠ`: admitted in both.
- **No regression.** `a`, `I`, `x`, `U.S.A.`, `A B C`, `Plan A and B`, `hat ̀ hat`, `a ̀ b`, `I ̀ am`, `x ̀ o x`, `A ́ B`, `I am here`, `the red hat`: admitted in both. `no hat`, `not red`, `n o hat`, `n ̀ o hat`, `without a hat`, `ban hats`: `negation_cue`.
- **Run time** (`denial_refusal`, Windows): 10x input gives 7-12x time for `a `, `n o `, `n ̀ `, `n ̀o `, `n א א א `, `n ̀ ̀ `, `a ̀ `, a lone mark; one start with 20000 marks 1.5 s; 2000 blocks of `n` + 50 marks 7.2 s. Linear; the skip loop is bounded because every start stops at the first letter that leaves the cue-prefix set.

### Evidence run

- `test_generation_keyword_gate_nofamily.py`, `_accent.py`, `test_generation_keyword_gate.py` through `test_slot.py`, `-n 2`, `-o pythonpath=<worktree>/src`: **1165 passed** (93 s). (The author's wider 2242-test run, including number-sense and ledger files, was not repeated: those files are unchanged in the delta.)
- `--hypothesis-profile=explore`, the 7 `property` tests of both files: **7 passed** (23 s).
- Mutants (scratch copy, `PYTHONPATH` and `-o pythonpath` on the scratch `src`, `image_correction.__file__` asserted inside it, new + accent files, `-x -n 2`): M1 `skipped = True`: survived, **equivalent** (N1). M2 `_mark_only` with `any` instead of `all`: **killed** (1 failed). M3 `_spaced_letter_cues` starts at any token (guard `if not _single_letter(first)` removed): **killed** (1 failed).
- Not rerun by instruction: ruff, mypy. Ubuntu CI `not_run` (second platform; all sweeps use `unicodedata` 15.0.0 here).
- Scratch `.tmp/nofamily-rev2/` deleted at the end.

### Coverage table

| Dimension | Result |
|---|---|
| F1-F4 fixed as classes | Clean (full code-point sweep, seven forms) |
| F4 raw-token exemption, `NÓ`/`Nơ`, invisible and compatibility forms | Clean |
| Regression: benign, real negation, run time | Clean |
| Edge and failure paths (`split`, `skipped`, apostrophe views) | Clean (N1 nit) |
| Skeleton fold of U+0345 | R1 (P2, pre-existing, residual) |
| Tests, explore properties, mutants | Clean: 2 of 3 killed, 1 equivalent |
| Docs vs code | Match; R1 missing from Residuals (with R1) |
| Configuration audit and literal classes | Clean (no deployment value added; `_NO_FAMILY_WORDS` safety-bound) |
| Lifecycle/cleanup | Clean: background sweeps finished, scratch deleted |
