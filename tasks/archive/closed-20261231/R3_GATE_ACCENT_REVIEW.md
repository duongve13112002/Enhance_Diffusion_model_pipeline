> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GATE-ACCENT review (fresh Sonnet reviewer, decision 243; single pass, decision 112)

Scope: `git diff 03dbe611 HEAD` in worktree `r3-gate-accent` (commit `b2995de0`). Approved scope: `ban`/`non` skeletons only; `no`/`not`, classes (b)/(c) are later tasks and not judged. Read-only except this file.

**Verdict: RETURN** (one P1: the exemption admits non-Vietnamese spellings, which breaks the stated fail-closed invariant).

## Findings

### F1 (P1, reproduced) `_accent_exempt` admits non-Vietnamese spellings that carry a tone mark on a consonant or a stacked tone mark

- **Where:** `src/image_correction/generation_keyword_gate.py:809-814` (`_accent_exempt`), relying on `auto_reference_negation.vietnamese_syllable` (`auto_reference_negation.py:198-205`).
- **Root cause:** `vietnamese_syllable` deletes every tone mark (grave, acute, tilde, hook, dot below) from the NFD form *wherever it sits* and only then matches the toneless shape regex. A tone mark on a consonant (`ń`, `ñ`, `ǹ`, `ṇ`, `ḅ`) or two tone marks on one letter therefore vanish, and the token looks like plain `ban`/`non`. `_accent_exempt` then sees `not folded.isascii()` (true, the stray mark), skeleton in `{ban, non}` (the skeleton drops marks) and `vietnamese_syllable` true, so the liftable English cue is dropped. The Step 0 invariant (condition 2: "a Vietnamese syllable") and the docs claim ("every look-alike spelling still refuse") are false for these tokens.
- **Exact inputs (each refused before this change by the skeleton `ban`/`non`; each now `denial_refusal(...) is None`, `denial_cue_spans(...) == ()`):**
  - `ban` + U+0301 (`bań`), `ban` + U+0303 (`bañ`), `ban` + U+0300 (`baǹ`), `ban` + U+0323 (`baṇ`), `ban` + U+0309;
  - tone mark on `b`: `b` + U+0301 + `an` (`b́an`), `ḅan`;
  - `non` family: `noñ`, `noń`, `Ǹon`;
  - stacked tones on a vowel: `ba` + U+0300 + U+0301 + `n` (`bà́n`);
  - a valid syllable plus a stray tone mark on the final consonant: `bàñ`, `báń`.
  - Sentence forms: `Draw bań plastic`, `Draw bañ plastic`, `Draw noñ-smoker` -> `None`. Roster subjects: `generation_subject_refusal("bań")`, `("bañ")`, `("noñ")` -> `None` (while `ban`, `no` -> `negation_cue`). Requirement `denied` marking (`generation_keywords.py:825`) uses the same function, so the same tokens are not marked denied.
- **Breadth (probe, `.tmp/r3-review/probe2.py`, deleted):** all 1- and 2-mark insertions into `ban`/`non` (3570 spellings, 5 tone marks, 3 quality marks, 9 other marks) checked against an independent strict oracle (tone mark only on a vowel base, at most one tone mark, quality marks only on their vowels). 336 distinct non-Vietnamese spellings are admitted. Non-tone marks (diaeresis, ring, macron, caron, Cyrillic or Greek letters, `ɓ`, `ŋ`) are correctly still refused.
- **Observed vs expected:** observed admission of `bañ plastic`, `noñ-smoker`; expected refusal (the exemption is for a marked Vietnamese syllable only). Ceiling of the effect: the same as the accepted Q6 residual (`bàn plastic`; a liftable cue only, `no`/`not` unaffected, the ledger still decides negation), but the accepted residual covers real Vietnamese spellings, not arbitrary diacritics; the brief's headline check ("no token outside the exemption gains admission") fails.
- **Minimal fix:** make condition 3 strict in `_accent_exempt`, for example require that every non-ASCII character of the NFC folded form is in a literal Vietnamese vowel inventory (`ăâêôơưđ` and the tone variants of `aăâeêioôơuưy`), so `ń ñ ǹ ṇ ḅ` and stacked tones fail; or check the NFD form: at most one tone mark and each tone mark directly after a vowel. Alternatively, fix `vietnamese_syllable` itself the same way, but it has other callers (not reviewed here), so a local fix is safer.
- **Bug class:** Unicode spelling, combining marks on non-Vietnamese letters / tone-mark placement. **Siblings probed:** NFC vs NFD (ok), case (ok), fullwidth and compat letters (admitted, same word after NFKC, intended), zero-width inside the word (ok: refused by control rule, and `ba<ZWSP>n` unmarked refused), Cyrillic/Greek/Latin-Extended confusables (refused, ok), non-tone marks (refused, ok), tone-placement variants of real syllables (`nôn`, `nõn`, `bà`/`bà` ok), hyphen/slash/underscore/dot/apostrophe gluing to `no` (`bàn-no`, `nón/no`, `bàn_no`, `bàn.no`, `bàn'no` all refused, ok), `bànno` / `nonbàn` (single unknown token, whole-word rule, same as before), soft hyphen between (`no­bàn` refused, ok).

### F2 (P2, reproduced) The new tests cannot see F1: the property oracle reuses the implementation's predicate

- **Where:** `tests/unit/test_generation_keyword_gate_accent.py:280-291` (`P3` property), also the "every marked syllable" tests at `:182-221`.
- **Observed:** P3 asserts `vietnamese_syllable(folded)` for any admitted cue-skeleton token, the very function the implementation relies on, so it cannot fail for F1 (`--hypothesis-profile=explore`: 2 passed; `ci`: pass). The `_LETTERS` alphabet does include the combining marks, so the generator did produce `bañ`-class tokens, but the oracle approved them. `_marked_syllables` builds only well-formed syllables, so it never tries a mark on a consonant either.
- **Minimal fix:** give P3 an independent oracle (strict NFD check as in F1) and add explicit rows for `bań`, `bañ`, `baṇ`, `ḅan`, `noñ`, `bà́n` in the refusal test (`test_a_look_alike_or_non_vietnamese_spelling_never_escapes`).
- **Bug class:** test oracle shares the defect of the code under test.

### F3 (P3, reasoned) Docs and docstring overstate the boundary

- `docs/generation-pipeline.md:133` says "every look-alike spelling still refuse"; `_accent_exempt` docstring (`:801-807`) says it is true only for a marked Vietnamese syllable. Both are false until F1 is fixed. After the fix they are accurate; the VOCAB_WIDEN row (`tasks/R3_VOCAB_WIDEN_TASK.md:113`) matches the code (only `no`/`not` remain).
- The task file's Step 0 invariant lists four conditions; the shipped predicate has three (the removal is explained in Steps item 2, which is fine). The Handoff says "uncommitted" but the work is commit `b2995de0` (nonblocking).

### F4 (P3, reasoned) Drift guard length cap

- `test_generation_keyword_gate_accent.py:201` filters `len(cue) <= 6`. A Vietnamese syllable can have 7 letters (`nghiêng`), so a 7-letter English cue sharing a skeleton would slip past the guard. No such English cue is plausible; nonblocking.

## Checks that passed

- **Fail-closed otherwise:** apart from F1, only tokens that are non-ASCII after NFKC/casefold, have skeleton `ban`/`non` and pass `vietnamese_syllable` gain admission. Unmarked `ban`/`non`, `Ban`, `BAN`, Cyrillic `bаn`, Greek `nοn`, `nö`, `bän`, `bån`, `bān`, `bǎn`, `ɓan`, `nо́n` (Cyrillic о + acute) still refuse.
- **Real negation stays refused** with an exempt neighbour (Vietnamese, English, mixed): `không có nón`, `bàn without`, `nón, but no bàn`, `bàn ngoại trừ nón`, `bàn chẳng có nón`, `bàn thiếu ghế`, `bàn exclude/except nón`, `bàn nor`, `nón sans bàn`, `bàn-less`, `bàn nón never`, `zero bàn`; all refuse. The `no`/`not` families (`nó nô nơ nốt nở nổ nợ nỗ`) stay refused (enumerated in the tests and the drift guard).
- **Callers:** both `denial_cues` consumers (`generation_keywords.py:330,383`) and `_denial`, `denial_refusal`, `generation_subject_refusal` reach the skeleton only through `_word_cue`; `_ZERO_WORDS` (zero quantity) is checked before the exemption and is not exempt. `generation_retrieval._views/skeleton_text` (`generation_retrieval.py:506`) is the caller-keyword overlap test against ledger-denied text; it is independent of the cue gate and only over-excludes, so it cannot admit. The lift path (`_cue_waiver`) never receives a key for an exempt token (no cue), so no new lift. Requirement `denied` marking and roster subject behave as claimed, apart from F1.
- **Tests run once:** `test_generation_keyword_gate_accent.py`, `test_generation_keyword_gate.py`, `test_generation_number_sense.py`: 1054 passed (limiter, worktree cwd, `-o pythonpath=<worktree>/src`). Accent properties with `--hypothesis-profile=explore`: 2 passed (blind to F1, see F2).
- **Drift guard works:** in a scratch copy, adding the liftable cue `bon` (marked syllables bón, bòn, ...) fails `test_a_new_english_cue_with_a_marked_vietnamese_syllable_needs_a_review`; adding `sans` (no Vietnamese syllable) passes, as intended.
- **Mutants (3, scratch copy, focused tests accent + gate; unmutated copy passed, 842 passed):**

  | Mutant | Result |
  |---|---|
  | A `skeleton in allowlist or vietnamese_syllable` instead of `and` | killed |
  | B `vietnamese_syllable(token.skeleton)` instead of the token | killed |
  | C skeleton allowlist condition dropped | survived: equivalent with today's tables (every liftable cue that has a marked syllable is `ban`/`non`); the explicit-set and drift tests guard the set, not this condition |

- **User text:** exact-phrase grep of the new test phrases (`Nón lá trên bàn`, `Vẽ nón lá`, `bàn không có ghế`, `đừng bỏ nón`, `nô lệ`, ...) against `data/requirement_experiment/` found none. The corpus is synthetic. This check covers only those phrases.
- **Mypy:** `mypy --platform win32` and `--platform linux` with the repository config (`files = ["src/image_correction"]`) from the worktree: both `Success: no issues found in 320 source files`. The implementer's "165 errors in 9 untouched test files" come from invoking mypy on explicit `tests/` paths: the repository config checks `src` only (CI runs plain `mypy`, `.github/workflows/cpu-ci.yml:131`), strict mode then reports the existing test doubles and `image_correction` is read as untyped. Not a defect of this branch (with that invocation I measured 265 errors in 14 files, 5 of them the unresolved `image_correction` import in the new test file; same cause).

## Coverage

| Dimension | Result |
|---|---|
| Fail-closed invariant | F1 (P1) |
| NFC/NFD, case, fullwidth, zero-width | clean |
| Combining marks on non-Vietnamese letters / tone placement | F1 |
| Cyrillic, Greek, Latin-Extended confusables, unprovable letters | clean |
| Glued punctuation, hyphen, slash, apostrophe, tokenizer views | clean |
| Real negation (vi / en / mixed) | clean |
| Callers (keyword set, `denied`, roster, overlap test, lift) | clean except F1 reach |
| Test independence | F2 |
| Drift guard | clean (F4 nonblocking) |
| Docs vs code | F3 (follows F1) |
| Mypy | clean (invocation artifact explained) |
| Config audit (safety-bound literal) | clean; no configurable value touched |
| Secrets / user text / lifecycle | clean; scratch deleted, no process left running |

`not_run`: full suite (worktree rule), Windows/Ubuntu CI, Gemini supplementary pass (later, decision 243).

## Delta re-review (fix round 1)

Reviewer: fresh Sonnet 5.5, read-only (decisions 112, 130, 385; R-239, R-261). Delta `git diff 40b671b8 HEAD` (`auto_reference_negation.py`, `generation_keyword_gate.py`, accent tests, docs, task file). Step 0: delta re-review only; no unknowns.

### Findings from the first review

| Finding | Status | Evidence |
|---|---|---|
| F1 (P1) lax spelling check admits `bañ`, `baṇ`, `bà́n`, ... | **Fixed** | Probe (reproduced): `strict_vietnamese_syllable` vs an independently written oracle (explicit 12x5 letter table and own regex, none of the implementation's tables), 400000 random strings over ASCII, the 7 Vietnamese letters, toned letters, 5 tone and 6 foreign combining marks, `ñńḅǹð`, fullwidth, Cyrillic/Greek/dotless-i look-alikes: 0 disagreements. `_TONED_VOWELS` has 60 single-character NFC entries. |
| F2 (P2) oracle shared the defect | **Fixed** | The test oracle is an explicit letter table; the 34-spelling enumeration (1- and 2-mark insertions, NFC and NFD) holds and is independent of the implementation. |
| F3 (P3) docs | **Fixed** | `docs/generation-pipeline.md:133` and the `_accent_exempt` docstring state the strict rule and match the code. |
| F4 (P3) drift-guard cap | **Fixed** | `_LONGEST_SYLLABLE = 8` equals `ngh` + 3 vowels + `ch/nh/ng`; drift test passes. |

### Hunt results

- **Wrongly refused (canonical forms):** probe (reproduced) enumerated 614208 Vietnamese syllables (every onset x 1-3 vowel nucleus x one tone at each vowel position x finals, NFD with canonical mark order): 0 refused. Old-style and new-style tone placement (`hoà`, `hòa`) are both admitted (no placement rule; one tone on a vowel). The 34 real marked `ban`/`non` spellings are admitted in NFC and NFD (test passes).
- **Wrongly admitted:** none. NFD forms, `ư`/`ơ` with a second mark (`nư̂́n` refused), `ð` and `đ` look-alikes, stacked tone marks, marks on consonants: all refused. No real negation admitted (no P1).
- **Second caller (`_word_cue`):** probe (reproduced) ran `denial_refusal` on 377460 real Vietnamese syllables (all onsets, 1-2 vowel nuclei, 5 tones, all finals) with the strict predicate and with the lax one patched in: 0 differences, so no real Vietnamese syllable is newly refused (`sẹm sìn nỉe` stay unrefused). Stray-mark foreign negators refuse (4 new tests pass).
- **Properties:** `--hypothesis-profile=explore`, accent properties: 2 passed.

### New finding

| # | Sev | Where | Input / observed vs expected | Evidence | Minimal fix |
|---|---|---|---|---|---|
| N1 | P3 (fail-closed over-refusal, no wrong pass) | `auto_reference_negation.py:220-232` (`strict_vietnamese_syllable`, via `_folded` NFC) | `"bá̆n"` (a, acute, breve in that order; also `"bá̂n"`): observed `denial_refusal` = `negation_cue`, strict False; expected admitted like `bắn` (`"bắn"` is admitted). A grave/acute/tilde/hook mark before a breve or circumflex has the same canonical class (230), so NFC does not reorder it and leaves a stray combining mark. The lax predicate admitted it. Very rare input (composed or quality-mark-first is normal). | reproduced | Put quality marks before tone marks (reorder in NFD) before NFC inside `strict_vietnamese_syllable`; or keep as a documented residual. |

### Evidence

- Three gate test files once through the limiter (`-n 2`, `-o pythonpath=<worktree>/src`, basetemp under `.tmp/r3-review2/pt`): **1083 passed** (matches the fix report).
- Mutants (scratch copy, accent file, 2 of 2): X1 `ñ` added to `_VIETNAMESE_NON_ASCII` (killed by the `bañ` row); X2 `_TONE_MARKS` added to the inventory (killed, 8 failures).
- Regression in the changed lines: none. `ruff`/`mypy`/docs not rerun (author ran them once on these bytes, decision 111).
- `not_run`: full suite (worktree rule), CI, Gemini pass.

### Verdict: ACCEPT

F1-F4 fixed, no admission of a real negation, no real Vietnamese syllable newly refused. N1 is P3 (fail-closed) and does not block; the PM may record it as a residual.
