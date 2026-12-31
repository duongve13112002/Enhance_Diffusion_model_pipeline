> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GATE-ACCENT: keyword gate refuses accented Vietnamese words through their ASCII skeleton

Brief: `.tmp/pm-state/briefs/gate-accent.full.md` (PM). Requirements: R-261 (intent met needs a job that is not capped), R-239/R-050 (keyword gate), decisions 282g, 336, 340, 344, 377 A.

## Task brief

- **Task name:** R3-GATE-ACCENT
- **Responsible role:** Sonnet implementer, Step 0 only in this turn.
- **Task difficulty and assigned model:** tier 2, Sonnet 5.5 (`claude-sonnet-5-5`), Claude Code.
- **Reasoning effort and reason:** not explicitly set by the brief; not claimed.
- **Preloaded skills:** none.
- **Current status:** Step 0 written; waiting for PM approval. No source edit, no commit.
- **What was already done:** read the gate, its callers and tests; measured the current behaviour with in-process probes (`.tmp/gate-accent/`, deleted at the end); prototyped the proposed rule by monkeypatching `_word_cue` in a probe only.
- **Expected output:** goal: a marked Vietnamese word such as `bàn` or `nón` no longer counts as an English denial cue, real negation still refuses. Done check: see Plan, finish line.
- **Constraints and security cautions:** fail closed; no suffix/stem rule (decision 282g); cue lists stay safety-bound literals.
- **What must not be repeated:** do not re-measure classes (b)/(c) here; they are reported, not fixed.
- **Ignored evidence paths:** `data/requirement_experiment/` (Git-ignored user data) was read only for token counts; `.tmp/gate-accent/` probes (deleted).

### Research required before code (answers)

| Question | Source | Finding | Class |
|---|---|---|---|
| What does a gate refusal do downstream? | `generation_keywords.py:727-739`, `generation_retrieval.py:169-183`, `generation_pipeline.py:2728`, `docs/generation-pipeline.md:19` | `keyword_refusal` returning a denial code makes the ENTITY `excluded` with `negation_scope_unproven`. For an original-prompt keyword that becomes a job cap (`run.caps.update(plan.keyword_set.cap_reasons)`). The image is still generated, but the job ends `completed_unverified` and never `completed`/passed. Other refusals (script, reference) give `query_unsupported`, also an original-keyword cap. The same function also marks a requirement `denied` (`generation_keywords.py:824-826`), so `bàn` as a requirement text counts as a denied item. So this over-refusal is not only a lost reference: it makes the job unable to pass (R-261). | source-verified |
| Why was the over-refusal accepted? | `tasks/R3_VOCAB_WIDEN_TASK.md` over-block table, row "Vietnamese syllable whose skeleton is an English cue" (`nơ nở nổ nốt nó`): "a marked syllable cannot be told apart from a diacritic-evasion form"; test `test_generation_keyword_gate.py:148-156` pins `nơ đỏ` refused. Decision 282g (`docs/note/N083`) moves negation to the ledger and keeps whole-word cues. Decision 340 adds the user's Vietnamese requirement set; DECISIONS_INDEX has no decision that accepts `bàn`/`nón` specifically. | The accepted rows list only `no`/`not` skeletons (`nơ nở nổ nốt nó`). `bàn bán bản nón` are not in the table: they are the liftable English cues `ban` and `non`, and were never reviewed as a cost. The docstring (line 70) says marked syllables are "matched exactly" but the code matches the English table on the skeleton first. | source-verified |
| Which English cues have a skeleton that is a real marked Vietnamese syllable? | `probe2.py`: every skeleton of `_ZERO_WORDS`, `_ENGLISH_NEGATION`, `_LIFTABLE_CUES` of 6 letters or fewer, all Vietnamese mark/tone variants, filtered by `vietnamese_syllable` | Exactly four: `no` (17 marked spellings: nó nô nơ nở nổ nỗ nợ nọ nỏ ...), `not` (17: nốt nót ...), both never lifted; `ban` (17: bàn bán bản bạn bẩn bận bắn bần ...) and `non` (17: nón nôn nõn nởn ...), both liftable. No other English cue has a marked Vietnamese syllable. | experiment (current source) |
| Do other layers refuse the same words? | `reviewed_ledger.py:118-144` markers use letter lookbehinds, so `bàn`/`nón` are not `no`/`ban`/`non`. `bản` is also `_VIETNAMESE_WEAK` (refused only near deixis); `nó` is `_VIETNAMESE_DEIXIS` (refused as deixis anyway). | Only the gate's skeleton path is involved for `bàn`, `bán`, `nón`; `bản` keeps its weak-noun rule. | source-verified |

## Step 0 (decision 336)

### 1. Unknowns, failure modes and questions

Unknowns: (1) whether a Vietnamese reviewer accepts a shape-based exemption (any marked syllable of `ban`/`non`) or wants a curated word list; (2) whether `no`/`not` families (`nô lệ`, `nơ`, `nốt`) may be freed too; (3) how the pre-registered requirement set treats a gate change after registration; (4) whether classes (b)/(c) are wanted at all.

Failure modes: freeing a word that hides a denial (diacritic or confusable evasion `bаn` with Cyrillic а, `n<ZWNJ>o`); NFC/NFD spellings of the same word giving different answers; a mixed-language prompt where one exempt word hides a real cue next to it; a later new English cue whose skeleton is a Vietnamese syllable being exempted by accident; tests that pin the old behaviour (`nơ đỏ`, `ba nó`).

Questions (ranked, with proposed answer):

1. **Do the never-lifted `no`/`not` families stay refused (`nó nô nơ nở nổ nợ nốt`)?** Proposed: yes, stay refused in this task. `no`/`not` are the core negators; the evasion class `nö hat` is the documented attack, and `nơ đỏ` is pinned by an existing test. Cost seen: 4 token occurrences in 122 lines (`nó` 3, `nơ` 1), and `nó` is Vietnamese deixis, refused as DEIXIS anyway. If you want `nô lệ`/`nốt`/`nơ` freed, say so: it needs its own pre-mortem because it changes the one rule the gate never lifts.
2. **Shape-based exemption or curated word list?** Proposed: shape-based. Exempt a token only if it is a marked Vietnamese syllable (`vietnamese_syllable`) and its skeleton is in the literal set `{ban, non}`. It needs no Vietnamese lexicon from me (I cannot verify one offline; any list I wrote would be an assumption). Non-words in the set (`bãn`, `nộn`) are harmless because `ban`/`non` are liftable cues, not core negators. A curated list is narrower; it needs a native reviewer.
3. **Classes (b) and (c): same task or separate?** Proposed: separate task(s). (b) unmarked Vietnamese-table forms in a marked prompt (`dung`, `chua`, `cho`) needs a prompt-context rule, which is weaker than the token-local rule here and trades against unmarked evasion (`khong`). (c) multi-syllable words (`không gian`, `thiếu nữ`) need a phrase allowlist for a never-lifted cue, and hyphen compounds (`free-reed`, `non-rigid`) are an English-side policy. Both are measured below but not changed.
4. **Pre-registered set:** the gate change alters which keywords are requested for prompts holding `bàn`/`nón`. Proposed: allowed (it removes a defect, not a gate), recorded in the task file and STATUS by the PM; prior GPU-round evidence stays valid as a record of what ran.
5. **Sealed set:** I read `data/requirement_experiment/` (note.txt, extra_cases.txt, 16 `infor.txt`) read-only and printed only cue words and counts. If that directory is the sealed set, tell me and I will drop it and use only a synthetic corpus.

### 2. Input -> result examples (workflow 377 A; "before" measured, "after" from the in-process prototype, `probe5.py`)

| # | Input | Before | After | Why |
|---|---|---|---|---|
| 1 | `Nón lá trên bàn` | refused `negation_cue` (cues `Nón`, `bàn`) | admitted | both are marked Vietnamese syllables of `non`/`ban` |
| 2 | `không có nón` | refused (`không`, `nón`) | refused (`không` only; never lifted) | real negation stays |
| 3 | `no hat` | refused | refused | English core negator |
| 4 | `nô lệ` (slave) | refused (`nô` = `no`) | refused (Q1: stays) | never-lifted family |
| 5 | `non la tren ban` (unmarked) | refused (`non`, `ban`) | refused | unmarked text is ambiguous and fails closed |
| 6 | `Nón lá, no hat` (mixed) | refused | refused (`no`) | exempt word does not hide its neighbour |
| 7 | `bàn không có ghế` | refused | refused (`không`) | same |
| 8 | `nö hat` (diacritic evasion) | refused | refused | `ö` is not a Vietnamese syllable |
| 9 | `bаn` with Cyrillic а, `bа̀n` | refused | refused | confusable letter is not a Latin Vietnamese syllable |
| 10 | `bàn` (decomposed), `BÀN`, fullwidth `ｂàｎ`, `b<ZWSP>àn` | refused | admitted | same word after NFKC/NFC and case folding |
| 11 | `a table (bàn) with no hat` | refused | refused (`no`) | English cue next to the word |
| 12 | `ban plastic`, `non-rigid` | refused | refused | English words unchanged |
| 13 | `bản đồ`, `bạn bè`, `bán hàng` | refused | admitted by the cue gate (`bản` stays a weak noun for reference safety only near deixis) | content words |
| 14 | `nón lá và nô lệ` | refused | refused (`nô`) | Q1 |

### 3. Fail-closed invariant (allowlist form) and pre-mortem

**Invariant.** A cue of the English tables (`_ZERO_WORDS`, `_ENGLISH_NEGATION`, `_LIFTABLE_CUES`) is read on the ASCII skeleton of every token. A token escapes that reading only if ALL of these hold; any other token is read exactly as today:

1. it is a word token and its NFKC/NFC case-folded form contains a non-ASCII character;
2. every letter of it is in the Latin family and it is a Vietnamese syllable (`vietnamese_syllable`);
3. its skeleton is in the literal allowlist `_ACCENT_EXEMPT_SKELETONS = {ban, non}` (an explicit set, never derived from `_LIFTABLE_CUES`, so a future liftable cue is not exempted by accident);
4. its folded form is not a Vietnamese cue (`_ACCENTED_CUES`) and not an unfoldable Latin letter.

The exemption lifts only the English-skeleton reading of that token. Vietnamese cues, foreign negators, reference safety (image nouns, deixis, weak nouns, numerals), zero words, bigrams, and every neighbouring token stay unchanged. Because the English-cue branch for `no`/`not` is above it, those two skeletons cannot be exempted by this rule.

| Bug class | Planned test |
|---|---|
| Unicode spelling / normalization: NFC vs NFD, case, fullwidth, zero-width, tone placement, precomposed vs combining | parametrized: every spelling of `bàn`/`nón` admitted, and of `nô`/`nó` refused; `bàn`, `BÀN`, `ｂàｎ`, `b<ZWNJ>àn`, `n<ZWNJ>o` |
| Confusables / look-alikes / mixed scripts | `bаn` (Cyrillic а), Greek `ν` in `nόn`, `nö`, `nön`, `bãn` with Latin Extended letters outside the Vietnamese set, ŋ-type unfoldable letter: all refused |
| Negation and quantity | `không có nón`, `đừng bỏ nón`, `bàn không`, `no bàn`, `bàn without chair`, `zero bàn`, `0 bàn`, `hai bàn` (numeral rule unchanged), `bàn​no` |
| Mixed language / neighbours | `Nón lá, no hat`, `a table (bàn) with no hat`, `ban plastic`, `non-rigid`, `free-reed` stay refused |
| Unmarked fallback | `ban`, `non`, `non la tren ban`, `con cho` stay refused (existing test unchanged) |
| Guard against drift | enumeration test: the set of English-table skeletons that have a marked Vietnamese syllable equals `{no, not, ban, non}` (fails when a cue is added that needs review); `_ACCENT_EXEMPT_SKELETONS` is a subset of `_LIFTABLE_CUES` |
| Callers / ledger lift | `generation_keywords` end-to-end with a trusted planner ledger: `Nón lá trên bàn` yields `request`, not `negation_scope_unproven`; a requirement text `bàn` is not `denied`; roster subject `generation_subject_refusal("bàn")` admitted |
| **Hypothesis property** | for any text built from random words of {exempt marked syllables, plain words, a never-lifted cue from `NEVER_LIFTED_REASONS`, English cues, zero words, unmarked `ban`/`non`, `no`/`nô`/`nó`}: (P1) if the unchanged gate finds a cue at a token that is not an exempt marked syllable, the new gate finds it too (no new admission outside the allowlist); (P2) inserting an exempt syllable never removes a refusal caused by another token; (P3) the set of tokens whose cue disappears is a subset of tokens passing conditions 1-4. Default `ci` profile derandomized; reviewers use `--hypothesis-profile=explore` |

### 4. Plan

What exists: `_word_cue` (`generation_keyword_gate.py:791-816`) with the English tables on the skeleton; tests `test_generation_keyword_gate.py:148-156`, `test_generation_number_sense.py:527-530` (pin the `no` family, unchanged by Q1).

Steps (after approval):

1. Add `_ACCENT_EXEMPT_SKELETONS` (safety-bound literal with reason) and the predicate `_accent_exempt(token)`; use it only on the `_LIFTABLE_CUES` line of `_word_cue`. Correct the docstring (line 70) and the comment at line 801 so they state what is matched exactly.
2. Tests as in the table above, in `tests/unit/test_generation_keyword_gate.py` (+ one ledger-level test in `test_generation_number_sense.py` or the negation ledger file); update the over-block table row in `tasks/R3_VOCAB_WIDEN_TASK.md` and the matching sentence in `docs/generation-pipeline.md` and `docs/note/N083` only if they name the behaviour (docs once, at acceptance).
3. Targeted mutants (about 3-10 on changed lines): drop condition 1, 2, 3 or 4; replace the allowlist with `_LIFTABLE_CUES`; make the exemption cover `no`; apply it to the Vietnamese-cue branch.
4. Measure the cost before/after (below), run Ruff and mypy once, focused tests only (no full suite in a worktree).

**Finish line (checkable):**

- examples 1-14 above hold as tests;
- the drift test and the Hypothesis property pass under the `ci` profile; the `explore` profile run is reported;
- the existing gate tests pass unchanged except the ones that pinned `bàn`-class behaviour (none found so far; `nơ đỏ` and `ba nó` stay);
- targeted mutants are killed or `not_run` with a reason;
- measured refused positives on the same prompt set fall by the class-(a) count, with zero new admissions among the negation rows.

**Cost to measure.** Baseline today (`probe3.py`, whole lines of `note.txt`, `extra_cases.txt` and the 16 `infor.txt`; 122 non-empty lines): 53 lines hold at least one cue token; class (a) appears in 14 lines (`bàn` 5, `nó` 3, `bạn` 3, `nón` 3, `bán` 2, `nơ` 1); 8 lines are refused only because of class (a). Other cue tokens, not changed here: `không` 19 (real negation or `không gian`), `cho` 14, `bỏ` 4, `xóa` 4, `vang` 3, `thiếu` 3, `chưa` 2, `bo` 2, plus `ban` unmarked 7, which is class (b). Expected after: the `bàn`, `bạn`, `nón`, `bán` hits go; `nó`, `nơ` stay (Q1); about 8 lines (minus those with `nó`/`nơ`) become admissible. After the change I will rerun `probe3.py` on the same files and add a synthetic corpus of 50 Vietnamese phrases and 30 negation phrases; the sealed set is not used (Q5).

**Configuration impact.** No schema, profile or runtime setting changes. The cue lists and the new `_ACCENT_EXEMPT_SKELETONS` are safety-bound literals (a Vietnamese-script exemption of two English skeletons, not a deployment choice); `_ACCENTED_NEVER_LIFTED`, `_ENGLISH_NEVER_LIFTED`, `_ZERO_WORDS` keep their class. Nothing changes class to `configurable`. Audit rows to fill at handoff: exemption set (safety-bound; override test n/a, since it is not configurable; refusal tests = the negative rows above), keyword length and scripts settings unchanged (existing tests).

**Evidence-hash scope impact.** No hash of the gate source or of its tables was found (`grep` for source/code/gate hash fields in `src/`: none; `ledger_sha256` covers the ledger, not the gate). The change alters derived behaviour only: keyword status (`request` instead of `excluded`/`query_unsupported`), and so the retrieval request and bundle for prompts that hold `bàn`/`bán`/`bạn`/`nón`. Frozen bundle hashes recorded earlier for such prompts would differ if replayed on the new code; their recorded runs stay valid as records. Needs PM note in STATUS (PM-owned, not edited by me).

**Residual risk to record:** `bàn plastic` written to hide `ban plastic` in an English prompt now passes the cue gate (liftable cue only). The ledger and the reviewed-scope check still decide negation (decision 282g); the core negators `no`/`not` are not exempt.

## Steps (PM approved Step 0; Q1-Q6 answered as proposed)

PM answers: Q1 `no`/`not` families stay refused; Q2 shape-based `{ban, non}`; Q3 classes (b)/(c) are separate tasks, not touched; Q4 allowed, recorded here (PM notes it in STATUS); Q5 `data/requirement_experiment/` is the user's pre-registered set, read-only counts only, no tuning, no user text in the repository; Q6 the `bàn plastic` residual is accepted.

1. **Source.** Added `_ACCENT_EXEMPT_SKELETONS = {ban, non}` and `_accent_exempt(token)` in `generation_keyword_gate.py`; `_word_cue` skips only the `_LIFTABLE_CUES` reading for an exempt token. Docstring and comment now say what is matched exactly.
2. **Simplification found by mutants.** The first draft had two more conditions (Latin-only letters, "not a Vietnamese cue"). Mutants dropping them survived: `vietnamese_syllable` matches Latin letters only, and `_word_cue` applies the Vietnamese cue tables and the unprovable-letter check whatever the predicate returns. Both were removed as dead code; the shipped predicate has three conditions: non-ASCII folded form, skeleton in the explicit allowlist, Vietnamese syllable.
3. **Tests.** New `tests/unit/test_generation_keyword_gate_accent.py` (72 tests, synthetic corpus): admitted spellings (NFC/NFD, case, fullwidth, zero-width, every marked syllable of `ban`/`non`), real negation and zero words beside an exempt word, the `no`/`not` families (every marked syllable), unmarked and English spellings, look-alike letters (Cyrillic, Greek, diaeresis, eng), the drift guard, two Hypothesis properties, and two ledger-level tests (trusted planner ledger requests `nón lá` and `bàn`; a negated hat is not requested).
4. **Docs once:** `docs/generation-pipeline.md` negation bullet and the `R3_VOCAB_WIDEN_TASK.md` over-block row. No `STATUS`/`DECISIONS_INDEX` edit (PM-owned).

## Completion report

- **Work completed:** the finish line below, all items met.
- **Result and evidence:** `Nón lá trên bàn` is admitted; `không có nón`, `no hat`, `nô lệ`, unmarked `non la tren ban`, `nö hat`, Cyrillic `bаn` and `Nón lá, no hat` still refuse (examples 1-14 are tests).

### Finish line check

| Item | Result |
|---|---|
| Examples 1-14 as tests | passed (`test_generation_keyword_gate_accent.py`, 72 passed) |
| Drift test and Hypothesis properties, `ci` profile | passed; `--hypothesis-profile=explore`: 7 passed (the two new properties and the five existing gate properties) |
| Existing gate tests unchanged | focused suite (gate, scripts, number_sense, negation_ledger, retrieval_attacks, name_*, index_heads, retrieval_config, retrieval, references, accent): 2316 passed, no existing test edited |
| Targeted mutants | 7 run, 7 killed (below) |
| Cost, same prompt files | refused lines 53 -> 46 of 122; lines refused only by class (a) 8 -> 1; class-(a) cue tokens `bàn` 5, `bạn` 3, `nón` 3, `bán` 2 -> 0 (`nó` 3, `nơ` 1 remain by Q1); synthetic: 45 of 45 Vietnamese phrases wrongly refused before, 0 after; 30 of 30 negation phrases refused before and after (0 new admissions) |

Commands (all through the test-slot limiter, `PYTHONPATH` and `-o pythonpath` = worktree `src`, `-n 2` at most, basetemp under `.tmp/gate-accent/`): `pytest tests/unit/test_generation_keyword_gate_accent.py -q`; the focused suite above with `-n 2`; the same two property files with `--hypothesis-profile=explore -k property`; `ruff format --check` (2 files already formatted), `ruff check` (all checks passed); `mypy` on the two changed files reports no error in them (it reports 165 errors in 9 other, untouched test files, not examined). The full suite was not run (worktree rule; Ubuntu CI is canonical): `not_run`. Windows/Ubuntu CI dispatch: `not_run`.

### Mutants (scratch copy `.tmp/gate-accent/mut`, focused tests: accent file plus `test_generation_keyword_gate.py`)

| Mutant | Result |
|---|---|
| M1 drop the non-ASCII condition (unmarked `ban`/`non` exempt) | killed |
| M2 drop `vietnamese_syllable` (look-alike letters exempt) | killed |
| M3 invert the skeleton allowlist check | killed |
| M5 allowlist = all `_LIFTABLE_CUES` (derived, not explicit) | killed by the explicit-set test |
| M6 exempt marked `no`/`not` syllables (`nó`, `nô`) | killed |
| M7 exemption ignored (old behaviour) | killed |
| M8 exemption always on | killed |
| two earlier mutants (Latin-only check, "not a Vietnamese cue") | survived as equivalent; the conditions were removed (Step 2) |

A first mutant run was invalid: one test row I edited afterwards (an Armenian letter whose skeleton holds no cue) failed on the unmutated copy too, so every mutant looked killed. I fixed the row, refreshed the copy, confirmed the unmutated copy passed, and reran all mutants; only that second run is reported.

### Research evidence

Added to the answers above: `vietnamese_syllable` (`auto_reference_negation.py:198-205`, regex `_VIETNAMESE_SYLLABLE` at 162-166) accepts Latin letters of the Vietnamese syllable shape only (source-verified); no `_ACCENTED_CUES` entry has skeleton `ban` or `non` (probe, source-verified); `generation_keywords.py:824-826` and `:727-739` and `generation_pipeline.py:2728` as in the table (source-verified). No external library or API is used.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `_ACCENT_EXEMPT_SKELETONS = {ban, non}` (new) | none (not a deployment choice: which two English skeletons a Vietnamese syllable escapes) | drift test pins it to the enumerated shared skeletons and to `_LIFTABLE_CUES` | n/a | override: not configurable by design; refusal tests: `no`/`not` families, unmarked and look-alike spellings (accent file) | safety-bound |
| `_LIFTABLE_CUES`, `_ENGLISH_NEGATION`, `_ZERO_WORDS`, `_ACCENTED_CUES`, `NEVER_LIFTED_REASONS` | unchanged | unchanged | unchanged | existing gate tests | safety-bound (unchanged) |
| `KeywordGate.max_characters`, `scripts`; `retrieval.*` settings | `generation_pipeline.retrieval` (unchanged) | unchanged | unchanged | existing `test_generation_retrieval_config.py` | configurable (unchanged) |

No model, provider, path, device, concurrency, timeout or lifecycle setting is touched. Retained literals in the changed path: the allowlist (safety-bound), the Vietnamese syllable regex (artifact-bound, in `auto_reference_negation`, unchanged); no `defect`.

### Problems, risks and remaining work

- **Residual (accepted, Q6):** `bàn plastic` written to hide `ban plastic` in an English prompt now passes the cue gate. `ban` is a liftable cue; the ledger and the reviewed-scope check still decide negation, and `no`/`not` are not exempt.
- **Evidence-hash scope:** no gate source hash exists; keyword status, and with it the retrieval request and bundle, changes for prompts holding `bàn`/`bán`/`bạn`/`nón`. A replay of an earlier run on this code would give a different keyword set; the earlier recorded runs stay valid as records (Q4). PM notes it in STATUS.
- **Not done by design:** class (b) (`dung`, `chua`, `cho`, unmarked forms in a marked prompt) and class (c) (`không gian`, `thiếu nữ`, `free-reed`, `non-rigid`) are separate tasks (Q3). The `no`/`not` families (`nô lệ`, `nơ`, `nốt`, `nó`) stay refused (Q1). After this change they are the only class-(a) cues left in the user's files (4 tokens in 122 lines).
- **Q5 compliance:** the user's files were read for counts only; no text of them is in the repository; the tests use a synthetic corpus and were not tuned to them.

## Handoff

- **Current status:** first attempt committed as `b2995de0` (review: RETURN, `tasks/R3_GATE_ACCENT_REVIEW.md`); fix round 1 is uncommitted in the worktree (PM commits), see `## Fix round 1 report`. Changed in the first attempt: `src/image_correction/generation_keyword_gate.py`, new `tests/unit/test_generation_keyword_gate_accent.py`, `docs/generation-pipeline.md`, `tasks/R3_VOCAB_WIDEN_TASK.md`, this file.
- **What was already done:** steps 1-4, mutants, cost measurement, scratch cleanup.
- **What the next agent must do:** review the delta (gate predicate and the new test file); the PM decides on classes (b)/(c) and the `no`/`not` families as separate tasks and records the Q4 note in STATUS.
- **What must not be repeated:** the mutant run (only the second, valid run counts); the cost measurement; re-deriving the `{no, not, ban, non}` set (pinned by the drift test).

## Fix round 1 report (round 1 of 3; decisions 112, 130, 336, 385; R-239, R-261)

Fixes the whole review list (`tasks/R3_GATE_ACCENT_REVIEW.md`) in one attempt. Not committed (the PM commits).

### Findings

| Finding | Fix | Evidence |
|---|---|---|
| F1 (P1, spelling validation too lax) | New `strict_vietnamese_syllable` in `auto_reference_negation.py` (exported; `vietnamese_syllable` unchanged): after NFKC, case folding and NFC every non-ASCII character is a Vietnamese letter (`ăâđêôơư` or one of the 60 vowel-with-one-tone letters), at most one character carries a tone, and the toneless shape matches. `_accent_exempt` uses it. Step 0 condition 2 now reads this way; the shipped predicate keeps three conditions (two dead ones were removed earlier, Steps item 2). | `bań bañ baǹ baṇ ḅan b́an noñ noń Ǹon bà́n bàñ báń` and the sentence forms are refused (parametrized rows); set test below |
| F1 sweep, caller `_vietnamese_clause` in `auto_reference_negation.py` | Clean, no change. A lax "Vietnamese clause" only switches the foreign-negator test to exact words, but then every token of that clause must be in `POSITIVE_WORDS`, so a stray-mark token still returns unproven; in a non-Vietnamese clause any non-ASCII token returns unproven. Probe: the 10 reviewer spellings, alone and with `nicht`: `clause_negation_proven` is False for all. | probe; test `test_the_clause_proof_does_not_trust_a_stray_tone_mark` (4 rows) |
| F1 sweep, caller in `generation_keyword_gate.py` (`_word_cue`, foreign and Vietnamese plain cues) | **Real hole, same class, fixed.** `not vietnamese_syllable(folded)` let a real foreign negator with a stray tone mark escape (`siñ`, `nè́`, `ńie`, `ṣem`). Probe over every ASCII word of `_FOREIGN_PLAIN` with 1-2 tone marks inserted: 5965 lax-only spellings checked, 5965 admitted before, 0 after; 18 foreign negators were reachable (`ga geen kein mai nao ne nee nein nem ni nie niet noch non nooit rien sem sin`). Now `strict_vietnamese_syllable`; a real marked syllable (one tone on a vowel) is matched exactly as before. | 4 tests `test_a_foreign_negator_with_a_stray_tone_mark_still_refuses`; mutant M5 |
| F2 (P2, test oracle shared the defect) | The test file holds an explicit letter table (`_TONED_ROWS`: 12 vowel rows x 5 tones, plus `ăâđêôơư`). P3 asserts `_inventory_spelling` from that table. The refusal test gets the reviewer's spellings (as `\N{...}` escapes) and the sentence forms, and also asserts a cue span. New enumeration test: every 1- and 2-mark insertion (15 combining marks, every gap) into `ban`/`non`; the admitted set must equal the explicit 34 spellings (17 per skeleton), in NFC and NFD. New unit test pins the predicate to the table and shows the lax reading still accepts `bañ`. | accent file: 101 tests |
| F3 (P3, docs) | `_accent_exempt` docstring states the strict rule; `docs/generation-pipeline.md:133` names the exact boundary (a tone mark on a consonant, a second tone mark, look-alike letters and other marks refuse); the Handoff status above shows commit `b2995de0`. The gate module docstring (lines 70-75) is accurate as written. | read back |
| F4 (P3, drift guard cap) | The 6-letter filter is now `_LONGEST_SYLLABLE = 8` with a comment (the longest string the syllable shape matches: `ngh` + three vowels + `ng`); the enumeration stays small. The shared set is still `{no, not, ban, non}`. | drift test passes |

### Checks (each once on the final bytes)

- Gate test files through the limiter (`-n 2`, `-o pythonpath=<worktree>/src`): accent + `test_generation_keyword_gate.py` + `test_generation_number_sense.py`: **1083 passed** (1054 + 29 new). Delta check for the changed caller (keyword_scripts, negation_ledger, retrieval_attacks, retrieval, index_heads, name_*, auto_reference_negation, auto_reference_keywords, retrieval_config): 1282 passed. Accent properties with `--hypothesis-profile=explore`: 2 passed.
- Mutants on a scratch copy, focused tests accent + gate; the unmutated copy passed (871 passed). All 7 killed:

  | Mutant | Result |
  |---|---|
  | M1 inventory check always true | killed |
  | M2 tone-count check dropped | killed |
  | M3 tone-count limit 2 instead of 1 | killed |
  | M4 shape check dropped from the strict predicate | killed |
  | M5 foreign-cue caller back on the lax predicate | killed |
  | M6 o-horn removed from the tone-bearing vowels (`nờn` refused) | killed |
  | M7 `_accent_exempt` on the lax predicate | killed |

- `ruff format --check`: `3 files already formatted`; `ruff check`: `All checks passed!`; `flake8` 7.3.0: no output (the three changed files). `mypy --platform win32` and `--platform linux`, repository config only, no test paths: `Success: no issues found in 320 source files` (both).
- Cost count, rerun on the same 122 lines (counts only; the source at `03dbe611`, `b2995de0`, now): refused lines 53 -> 46 -> **46**; class-(a) cue tokens (`bàn bạn nón bán bản bẩn nôn`) 13 -> 0 -> **0**; synthetic Vietnamese phrases refused 45/45 -> 0/45 -> **0/45**; synthetic negation phrases refused 30/30 -> 30/30 -> **30/30**. The first attempt's synthetic corpus was deleted, so the 45 + 30 phrases were rewritten in the scratch probe (same sizes, not the same strings); the 122-line counts read the user's files read-only and keep no text. The strict predicate changes no count on the real lines.
- `not_run`: full suite (worktree rule; Ubuntu CI is canonical), Windows/Ubuntu CI dispatch, Gemini pass (later, decision 243).

### Configuration audit (delta)

| Value | Class | Note |
|---|---|---|
| `_TONE_BEARING_VOWELS`, `_TONED_VOWELS`, `_VIETNAMESE_NON_ASCII` (new, `auto_reference_negation.py`) | artifact-bound (the closed Vietnamese letter inventory, not a deployment choice) | pinned by the explicit table in the tests (60 toned letters, 34 admitted spellings) |
| `_ACCENT_EXEMPT_SKELETONS`, cue tables | safety-bound, unchanged | |
| `_LONGEST_SYLLABLE = 8` (test file) | test-only | |

No configurable value, schema, profile, model, path, device or lifecycle setting is touched; no `defect` literal.

### Residuals and notes

- Still accepted (Q6): `bàn plastic` (a real marked syllable) passes the liftable-cue gate. The strict rule closes arbitrary diacritics, not real Vietnamese spellings. The tone/final-consonant orthography (stops `c ch p t` take only two tones) is not enforced; `ban` and `non` end in `n`, so it cannot matter for the exempt skeletons.
- Evidence-hash scope: the caller change in `_word_cue` makes the status stricter for foreign negators with stray tone marks (fail closed); no hash covers the gate source.
- Scratch under `.tmp/gate-fix/` deleted at handoff.
