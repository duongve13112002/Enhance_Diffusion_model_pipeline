> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-READING: multilingual word numerals and lenient/relative count forms read by the application (decisions 298e, 299d)

## Task brief

- **Task name:** R3-COUNT-READING
- **Responsible role:** `sonnet-count-reading`, implementer
- **Task difficulty and assigned model:** high risk (parser, false pass); Claude Code, Claude Sonnet 5.5 (`claude-sonnet-5-5`), `sonnet-implementer-high`
- **Reasoning effort and reason:** high (set by the brief).
- **Preloaded skills:** none loaded.
- **Objective:** (1) word-numeral readers for many languages, each independent (I2); (2) the application reads the lenient forms ("at least / at most N"), the relative forms ("add two more") and the range form of a two-number text, in the supported languages; the VLM can only demote (I1); nouns are bound to the ledger entity (I3); (3) remove the COUNT-FIX residual rows this fixes.
- **Requirements:** R-050, R-073, R-195, R-246 (also R-218, R-248).
- **Decisions:** 298e, 299d, 295, 282, 278, 130.
- **Base:** `65e41963` (worktree `.tmp/worktrees/r3-count-reading`, branch `r3-count-reading-20261013`).
- **Constraints:** reading modules only; no coordinator, support code or edit plan change (R3-COUNT-REMOVE runs in parallel); CPU only; no installs; no `.git` writes.

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Is there a maintained library that reads word numerals? License, languages, version, wheels | PyPI `text2num` 3.1.0 (released 2026-08-21) and github.com/allo-media/text2num | page summary (WebFetch) | MIT; Danish, Dutch, English, French, German, Italian, Portuguese, Spanish; **no** Russian, Vietnamese, Indonesian, Thai, Korean, Japanese or Chinese ("Russian and Catalan not yet ported"); compiled Rust wheels (Windows 32/64, Linux x86_64/aarch64, CPython 3.8-3.15) | documented |
| Does it fit a fail-closed reader? | same | summary | `text2num(text, lang)` parses one phrase and raises `ValueError`; `alpha2digit` rewrites free text and is greedy ("parsing is relaxed/greedy by default", `threshold` over-converts, e.g. German "erste" to "1..") | documented |
| Decision | this task | n/a | **Project tables per language, no new dependency.** The library lacks 7 of the 14 required languages, is greedy where I2 needs one closed numeral at a time, adds a compiled dependency to the Windows/Linux locks, and a reader you cannot enumerate cannot be fenced by an allowlist (decision 130). PM approval is therefore not needed. If the PM later wants a cross-check, `text2num` could serve as a test-only oracle for the Latin-script languages; it was **not** installed or run here. | assumption (design) |
| What readers exist today? | `add_counts.numeral_tokens/numeral_values` (digits of any script, structural Han), `observation_audit.english_numeral_reading` (1..999), `count_observation.read_numerals` | source-verified at `65e41963` | Every non-English word numeral is unread and stays untyped | source-verified |
| How is a count bound to its noun? | `observation_audit.trusted_count/exact_count_total` (I3), `LedgerRequirement.depends_on` (`requirement_ledger.py:263-290,395-430`), `generation_acceptance._ledger_rows` | source-verified | Edit verification requests carry no `depends_on` (`visual_composition.py:720`); generation ledgers do | source-verified |
| Where does the reply's form enter? | `observation_verify._counted`, `count_observation.count_check_status` | source-verified | Wire form and number are the VLM's; the app only compares | source-verified |
| Native-language numeral systems used for the tables | project knowledge of standard orthography (Vietnamese, Indonesian, Russian, German, Spanish, Portuguese, Italian, French, Thai, native Korean, native Japanese) | no primary document fetched | **assumption**: the tables are written from the standard cardinal rules and checked by independent known-answer rows plus an independent test-side spelling generator; no native-speaker review. Reviewers should treat each table as unreviewed linguistics | assumption |

## Configuration impact (written before code)

- **None for deployment values.** No model, provider, path, device, resource, concurrency, timeout or lifecycle setting changes. The supported-language set, the 1..999 range (`COUNT_VALUE_MAX`), the comparator and relative marker words and the classifier lists are **protocol-bound parser vocabulary** of the closed grammar, like the decision-278 English tables; none is a deployment choice. The set is listed in `count_numerals.SUPPORTED_LANGUAGES` and tested.
- The reading can only make a check stricter or lift the strict equality rule on an application-read, entity-bound lenient form; it adds no switch, because turning it off would only restore the attempt-4 pass-rate cost.
- Plumbing: `VerificationRequirementInput.count_entities` (optional, excluded from the wire when empty, so existing request hashes stay) and `observation_verify.assemble_*(count_entities=...)`.

## Invariant (fail-closed allowlist, stated before code)

1. **Reading is an allowlist per language.** A language reader returns a value only for a numeral span spelled in its closed table; every other span, case form, ordinal, multiplier, hyphenated compound or ambiguous word is skipped and marks the reading incomplete; a skipped span never hides another (I2). Readers are independent: each reads the text alone, and the union of the values feeds the contradiction check.
2. **The application reads the form (I1).** A lenient or relative form lifts the strict equality rule only when the app reads `(form, number[s])` from the requirement text with the closed marker tables of the supported languages, the whole text is that one phrase, the counted noun phrase is the recorded text of a bound ledger entity (I3), **and** the reply's form and number equal the app's reading. Anything else keeps the strict rule: every readable numeral must equal the reply's number and the observed count.
3. **The reply can only demote.** The status is never raised; a missing or disagreeing field demotes.
4. **`typed` needs the app-read form when the numeral comes only from a new foreign reader**, so a foreign word numeral never types an F2/F4 input from the VLM's form alone.
5. **Relative forms compare against the source count only when the verifier supplies one.** The current verifier wire has no source count, so a relative form stays `unverifiable` (no false pass) until a wire revision adds it (residual R-REL below).

## Progress log / handoff note (session 1)

- Read: `count_observation.py`, `observation_audit` (278 grammar, `english_numeral_reading`, `trusted_count`), `add_counts.py`, COUNT-FIX task residuals, `observation_verify._counted`, `visual_verifier.VerificationRequirementInput`, `generation_acceptance._ledger_rows`.
- Decisions: no library (see Research evidence); new modules `count_numerals.py` (per-language cardinal readers, table generated forward and reversed, so parsing is a dict lookup) and `count_claims.py` (lenient/relative/range frames); wiring in `count_observation.py`; generation path plumbs bound entities (`count_entities`); edit path has no `depends_on` in its request, so lenient lift stays strict there (residual).
- Scope files to add to the five evidence scope lists: `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`, `scripts/wp9_gemini_diagnostic.py`.
- **Next:** `count_numerals.py` + tests; `count_claims.py` + tests; wiring; scope lists; lint; mutants; audit; N087 + residual rows.

## Progress log (session 2)

- Written: `src/image_correction/count_numerals.py` (readers vi id ru de es pt it fr th ko ja; `SUPPORTED_LANGUAGES`, `WORD_READERS`, `read_word_numerals`, `phrase_value`, `numeral_prefix`, `fold_text`; tables are generated forward and reversed, `_build` raises on an ambiguous spelling), `src/image_correction/count_claims.py` (`read_claim(text, bound_entities) -> CountClaim | None`; kinds EXACT, AT_LEAST, AT_MOST, RANGE, MORE, FEWER; `CountClaim.admits/target`), and in `observation_audit.py` two small public helpers `english_cardinal_phrase`, `entity_phrase_matches`.
- Design fixed: `CountObservation` is unchanged (evidence shape and hashes stay); the claim lift lives in `count_check_status(answer, text, observation, bound_entities=())`: lift only when `read_claim` returns a claim of EXACT/AT_LEAST/AT_MOST/RANGE kind, the reply form and number agree with it (RANGE: AT_LEAST low or AT_MOST high), and `claim.admits(observed)`; otherwise the strict rule. Relative claims never lift (no source count, residual R-REL).
- `typed` rule 4: if foreign-reader values are in the text, `typed` needs an app-read claim of the reply's form and number (`observe_count(..., bound_entities=())`).
- Remaining: fix CJK layouts (try A and B for every char language; ranges with `~`), wire `count_entities` through `VerificationRequirementInput`, `observation_verify`, `generation_acceptance`; scope lists; tests (per-language Hypothesis); lint; mutants; audit; N087 and residual rows.


## Progress log (session 3)

- Wired and import-checked: `count_entities` cap is 512 (the ledger bound); `count_numerals`, `count_claims` added to the five evidence scope lists.
- **Cross-language collision defect found by the English property test and the independent oracle, fixed:** (a) the French reader read "six" inside "five hundred fifty-six" and "onze"/"quatorze" inside "soixante-et-onze"; Spanish "uno" inside Portuguese/Italian compounds, etc. Fix: `observation_audit.mask_english_numeral_runs` (foreign readers do not see multi-word English numeral runs), `count_numerals.mask_foreign_numeral_runs` (English reader does not see multi-word spaced-script foreign numerals; only NFKC-stable text is masked), and `count_numerals._read_spaced_together` (one shared token list; a numeral read inside a longer numeral of another reader is dropped; a part word one reader cannot place is excused when another reader reads it).
- Tests written: `tests/unit/spelling_oracles.py` (test-only, independently written spellings for vi id ru de es pt it fr th ko ja), `tests/unit/test_count_numerals.py` (properties per language + exhaustive companion + known answers + fail-closed negatives + collisions, all passing). `test_count_observation.py`: "drei" rows changed to Dutch "drie" (German is now read).
- Known skipped (read as nothing, never a wrong value): de "elf", es "once" (ambiguous with English), pt "um", fr "un" (articles), ko determiners without a counter.
- **Next:** claims tests (`tests/unit/test_count_claims.py`), I1/I3 tests for `count_check_status`/`is_typed`, plumbing tests (`count_entities` excluded when empty, validator, generation_acceptance binding), full focused run, ruff/mypy/flake8, mutants, audit, residuals, N087, cleanup `.tmp/r3-count-reading`.

## Progress log (session 4)

- Plumbing tests written (`tests/unit/test_count_entities_plumbing.py`, 10 passing); `generation_acceptance_doubles.report_for_request` passes `count_entities` like the live verifier. The broader generation, verifier and observation suites pass (449). Ruff check and format, flake8 and mypy are clean on the changed files (`# noqa: RUF001` only on the CJK/Cyrillic literals the readers need). 10 of 11 mutants killed; M8 is equivalent (below). N087, the COUNT-FIX residual rows and the notes index are updated (docs once).

## Completion report

### Work completed

- `count_numerals.py`: closed-table readers for vi id ru de es pt it fr th, native Korean (1..99) and native Japanese (1..9); ambiguity and soft-part rules; cross-reader collision masks.
- `count_claims.py`: `read_claim(text, bound_entities)` reads the whole text as one EXACT, AT_LEAST, AT_MOST, RANGE, MORE or FEWER claim in en vi id ru de es pt it fr zh ja ko th.
- `count_observation.py`: `claim_agrees`, `is_typed` rule 4, `count_check_status` lenient lift (only entity-bound, only when the reply's form and number equal the application's reading, only when `claim.admits(observed)`), relative claims always `unverifiable`.
- Generation plumbing: `VerificationRequirementInput.count_entities` (bounded 512, left off the wire when empty), `observation_verify`, `visual_verifier._validate_generation_output`, `generation_acceptance.build_generation_verification_request` (ENTITY texts via `depends_on`).
- Supported word-numeral languages (truthful list, `SUPPORTED_LANGUAGES`): English (existing), digits of any script, Han (existing), vi, id, ru, de, es, pt, it, fr, th, ko (native), ja (native 1..9). Anything else (for example Dutch "drie", Czech, Polish, Arabic, Hindi, Turkish) stays unread and untyped.

### Result and evidence

- New tests: `test_count_numerals.py` (83), `test_count_claims.py` (197), `test_count_entities_plumbing.py` (10). Per language: a Hypothesis property (every N in the language's range reads back as N from an independently written oracle `spelling_oracles.py`, any other number contradicts) plus an exhaustive companion over the whole range through the combined reading.
- Focused run on the final bytes (the three new suites, `test_count_observation`, `test_fix282_count_reading`, `test_fix282_numerals`, `test_count_attestation`, `test_generation_count_reseed`, `test_evidence_hash_scopes`, the golden and depth tests): **972 passed** (3 warnings, none from changed code), through the limiter with `-n 2`. Broader generation/verifier suites: 449 passed.
- Targeted mutants (scratch copy, focused tests only, 2 workers): M1 relative early return off, M2 at-least agreement ignores the form, M3 foreign numerals type without a claim, M4 cross-reader containment off, M5 English reader not masked, M6 any bound entity matches, M7 range high bound exclusive, M9 verifier drops the entities, M10 every entity bound, M11 lift ignores `admits`: **all killed**. M8 (lift ignores `direction is MATCH`) **survived and is equivalent**: `claim_agrees` forces the reply's number to equal the claim's bound, so `MATCH` is implied by `admits` for every kind; the guard stays as defence in depth.

### Important changes and reasons

- Languages share numeral words ("uno", "six", "onze"), so independent readers would read a part of another language's compound as a separate numeral and demote correct counts. Fixed with containment of spans across the spaced-script readers and masks between the English and foreign readers (found by the oracle, now exhaustive tests).
- A foreign numeral could otherwise be typed from the reply's form alone (I1 hole): `is_typed` needs the application's own claim reading in that case.
- Relative claims had passed strictly when the observed count equalled the amount ("add two more mugs" counted 2): now always `unverifiable`.
- Existing "drei" rows in `test_count_observation.py` changed to Dutch "drie" because German is now read.

### Problems, risks and remaining work (residuals; PM decision pending user review)

- **R-REL:** relative forms stay `unverifiable` (no source count on the verifier wire). A wire revision would add it.
- **Edit path:** the edit request carries no `depends_on` binding, so lenient forms keep the strict rule there.
- **F4 attestation** (`exact_count_total`, `attested_match`) stays English-only (R3-COUNT-REMOVE's area).
- Ambiguity costs, all demotions: "dos" in Portuguese text reads as Spanish 2; Vietnamese needs diacritics; Korean "열" (10) reads only before a counter and Sino-Korean and on'yomi numerals are unread; Thai word-internal matches are possible; Russian genitive/oblique forms ("не менее трех кружек") read nothing; relative forms (leading and trailing markers, every language including ja/ko/th) are read by `reads_relative` and are `unverifiable` on every path since attempt 2.
- **The linguistic tables are not reviewed by native speakers**; the oracle is written by the same author from the same rules (assumption in Research evidence).

### Configuration audit

Configuration impact: none (see above). No setting, default, profile, endpoint, path, device, timeout or lifecycle value is added or changed.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Supported language set, per-language numeral tables, comparator and relative marker words, classifier lists (`THAI_CLASSIFIERS`, `KO_COUNTERS`) | none (closed parser vocabulary, like the decision-278 English grammar) | `_build` raises on an ambiguous spelling; registry test pins `SUPPORTED_LANGUAGES` = readers = oracle | n/a | unsupported languages read nothing (`test_articles_ordinals_and_unsupported_languages_read_nothing`) | protocol-bound |
| Count range 1..999 (`COUNT_VALUE_MAX`) | existing constant (`add_counts`) | registry test asserts 999; wire fields `le=COUNT_VALUE_MAX` | n/a | out-of-range counted value is `unverifiable` (existing test) | protocol-bound |
| `count_entities` cap 512 and item length 4096 | `VerificationRequirementInput` field limits (the ledger's requirement bound and text bound) | pydantic `max_length` | n/a | `test_the_entity_list_is_bounded_and_non_blank` (512 passes, 513 and empty fail); `test_entities_belong_to_a_count_row_with_a_count_text` | protocol-bound |
| Lenient lift on or off | none (no switch; off would restore the attempt-4 pass-rate cost) | bound-entity plumbing | n/a | `test_the_lenient_claim_lifts_only_for_a_bound_entity` (bound lifts, unbound keeps the strict rule) | safety-bound (I3) |
| Test spellings, nouns and sentences | n/a | n/a | n/a | n/a | test-only |

No literal in the changed path is a `defect`.

### Research evidence

See the table above (library check, existing readers, binding path, reply path, orthography assumption). No external function beyond the standard library was added (`re`, `unicodedata`, `dataclasses`, `enum`).

### Stale evidence (PM refreeze)

- WP9 manifests: the five evidence scope lists gained `count_claims.py` and `count_numerals.py` (`flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`, `scripts/wp9_gemini_diagnostic.py`); `tests/unit/test_evidence_hash_scopes.py` passes on these bytes.
- Count-bearing verifier evidence: the reading changed (more numerals typed, lenient lift, relative demotion), so earlier count verdicts are stale.
- Generation verification requests whose COUNT items are bound to ENTITY items by `depends_on` carry `count_entities`, so their request digests change; requests without a binding keep their digest (empty tuple excluded from the wire).
- Golden and depth tests (`test_auto_reference_off_golden`, `test_json_depth`, `test_r3_depth_attempt2/3`): pass in the 972-test run; no golden or depth fixture was staled.

### not_run

- Live verifier/VLM, R-073 qualification, GPU, network, paid calls (barred by the brief).
- Full suite and Windows/Ubuntu CI (worktree rule; PM-owned).
- Hypothesis `explore` profile (the reviewer's hunt).
- Native-speaker review of the tables.

## Handoff

- **Current status:** all three scopes implemented and tested on CPU; lint, format, mypy and flake8 clean; 10/11 mutants killed, 1 equivalent. Nothing committed (PM commits).
- **What was already done:** everything in Completion report; docs once (N087, notes index, COUNT-FIX residual rows). `.tmp/r3-count-reading/` removed.
- **What the next agent must do:** reviewers (Opus, Gemini): single-pass review of `count_numerals.py` collision masks, `count_claims.py` grammar and `is_typed` rule 4, hunting with `--hypothesis-profile=explore`; PM: rule on the residuals, refreeze WP9 manifests, run Ubuntu CI, integrate with R3-COUNT-REMOVE (the F4 attestation stays English-only here).
- **What must not be repeated:** the focused runs, the 449-test generation sweep and the 11 mutants on these bytes; the per-language oracle probe.

## Attempt 2 (fixes the full deduplicated review list once; decisions 112, 130)

Implementer `sonnet-count-reading`. Inputs: Opus review (F1-F8, R1-R3) and Gemini review (F-01..F-04). Requirements: R-073 family (count reading), I1-I3.

### Class sweep (bug class, root cause, siblings probed)

| Finding | Bug class and root cause | Fix (class level) | Siblings probed and pinned |
|---|---|---|---|
| Opus F1 | Range reader ignored the lead: `_chars_range` ran for every lead, dropping "reduce/add/at least" | `_chars_from` reads a range only for a neutral (EXACT) lead; `reads_relative` demotes relative leads, trailing markers and the Thai opener | zh, ja, ko, th, every `_RANGE_LEADS` lead x joiner; Hypothesis property per language |
| Opus F2 | Scale/multiplier words read as plain numbers, entities swallowed them | per-language `multipliers` tables, `compound_scales` ("tausend", "mila"), `THAI_SCALES`, `_CHAR_MULTIPLIER`; `_entity_ok` requires complete readings | vi, id, ru, de, es, pt, it, fr, en, zh/ja/ko/th characters; `_SCALE_PAIRS`; entity "mil tazas" refused |
| Opus F3 | Two digit definitions (NFKC fold vs 282d) | `_digits_agree` gates `read_claim` on the raw text, run by run | "1²", "⑫", "1٢", fullwidth, "1,200", "2~4" |
| Opus F4, Gemini F-03 | Cross-language homographs typed by the wrong reader | `ENGLISH_OWNED={"six"}` dropped from foreign readers; "cent", "Uno", "venti", "Otto", "Lima", "seize" read but never typed (`ambiguous`); "elf", "once" incomplete | exhaustive English 1..999 typed+attested with `count_entities=()`; cross-language property per speller; both explore failures fixed (`_SKIPPED["fr"]` gains "six") |
| Gemini F-01, F-02, Opus F6 | Korean determiners and "열" read without a counter, in both readers | `korean_numeral` (one gate: value, tail, blocked) used by the word reader and `numeral_prefix`; "열" is determiner-only; ordinal "째" and multiples block | "세모난 컵", "고양이 세 이상", "두 번째", "한 쌍", "열 마리", particle forms |
| Opus F7 | Table misreads | Italian "tré"/elision ("centuno", "centotré"); "hai chục" multiplier; Japanese "も" emphasis; Thai "ระหว่าง…ถึง" opener; ordinals | each input is a tracked test |
| Opus F8 | Relative amounts passed `satisfied` on the strict path | `count_check_status`: UNVERIFIABLE when the claim is relative or `reads_relative(text)` | with/without entities, EXACT and AT_LEAST replies, every language's leads and trailing markers |
| Gemini F-04 | Spaced dash "2 - 4" not one token | `_SPACED_DASH` in `_normal`; a digit range with no claim is UNVERIFIABLE (`reads_digit_range`) | hyphen, en dash, em dash, `~`, `〜`, "at least 2-4" |
| Opus F5 | Surviving mutants R1-R3 | one targeted test each | killed below |

### Tests

- New `tests/unit/test_count_reading_classes.py` (186 tests, own English `spell` oracle): every finding input, Hypothesis properties per language and one cross-language property, exhaustive English 1..999, R1/R2/R3 tests. `test_count_numerals.py`: `_SKIPPED["fr"]` gains "six".
- 712 passed (91 s): the five count files + `test_evidence_hash_scopes`. 301 passed: `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_json_depth`, `test_r3_depth_attempt2`, `test_r3_depth_attempt3`.
- `--hypothesis-profile=explore` once over the five count files: all passed (`test_count_numerals` 83 passed after the "six" fix).
- `ruff format --check` (5 changed files): `5 files already formatted`; `ruff check`: `All checks passed!`; flake8: no output; mypy: `Success: no issues found in 5 source files`.
- Commands ran through `tools/agent-workflow/test_slot.py`, project `.venv`, `-n 2`, scratch under `.tmp/r3-count-reading/`.

### Mutants (scratch copy, focused tests, changed lines)

17/17 killed: R1 (`_entity_ok` without foreign/complete), R2 (RANGE at-most `>=`), R3 (first of several claims), range for any lead, digits gate off, `reads_relative` off, `reads_digit_range` off, `ENGLISH_OWNED` empty, Korean blocked off, Korean determiner without counter, compound scale off, Thai scale off, spaced dash off, Japanese emphasis off, character multiplier off, Thai opener off, trailing relative off. No survivors. Attempt-1 mutant replays: `not_run` (target unchanged).

### Planned, not residual

Attempt 3 (the PM schedules it after R3-COUNT-REMOVE merges, before the GPU round): relative forms read against a real source count need the source-count observation COUNT-REMOVE adds. Until then relative forms are `unverifiable` on every path (the residual row above is corrected).

### Configuration audit (attempt 2)

Configuration impact: none. New scale and multiplier words, `ENGLISH_OWNED`, `THAI_SCALES`, `_KO_MULTIPLIERS`, `_KO_ORDINAL`, `_JA_EMPHASIS`, `_CHAR_MULTIPLIER`, `_SPACED_DASH`: **protocol-bound** parser vocabulary (closed grammar, no deployment choice), pinned by the tests above. Test spellings and sentences: **test-only**. No `defect`.

### Stale evidence (updated)

- Hash-scope lists unchanged (`count_claims.py`, `count_numerals.py`, `count_observation.py` already scoped); `test_evidence_hash_scopes` passes on these bytes. The PM refreezes WP9 manifests.
- Count verdicts from attempt 1 are stale again: more forms are unreadable or `unverifiable` (scale words, relative forms on the strict path, digit ranges, Korean determiners, "six" ownership); no verdict becomes more permissive.
- Generation requests with `count_entities` keep their digests; golden and depth fixtures unchanged.

### not_run

Live VLM/GPU/network, full suite and CI (PM-owned), native-speaker review of the new tables, replay of attempt-1 mutants.

### Handoff (attempt 2)

- **Current status:** all ten items implemented and tested on CPU; lint, format and mypy clean; 17/17 mutants killed; docs updated (N087, notes index, residual row, module docstrings). Not committed.
- **What was already done:** class sweep above; tests; mutants; docs once; `.tmp/r3-count-reading/` removed.
- **What the next agent must do:** the PM commits attempt 2; a fresh delta review of the listed findings only; then attempt 3 (source-count relative reading) after R3-COUNT-REMOVE merges.
- **What must not be repeated:** the full explore hunt, the exhaustive English test, or the mutants above on unchanged lines; do not resolve homographs by language (it would drop Indonesian "lima", Italian "otto"); do not NFKC-fold digits.

## Attempt 3 (redesign: fail-closed allowlist grammar; decision 130)

Implementer `opus-countread-a3` (Claude Opus 5.5, effort xhigh). Inputs: `R3_COUNT_READING_REREVIEW_CLAUDE.md` (RETURN: N1, N2, N3, M3), `R3_COUNT_READING_REREVIEW_GEMINI.md` (ACCEPT).

### Progress log (session 1)

- Read: attempts 1-2 above, both round-2 reviews, `count_claims.py`, `count_numerals.py`, `count_observation.py`, `observation_verify._counted`, `candidate_coordinator` F4 attestation (`:1420-1539`), N087.
- Callers of the count reading: only `observation_verify._counted` (status, typed) and the F4 attestation (`attested_match`, English grammar `exact_count_total`).
- **Next:** inventory of real COUNT texts (planner contracts, ledger fixtures, R3-E2E cases), then the grammar redesign.

### Progress log (session 2)

- Inventory so far, gold COUNT texts (`tests/fixtures/planner_heldout_wp13.json`), each with its bound entities:
  - "Ba chiếc đèn lồng" → ["đèn lồng"]
  - "两只" → ["猫"]
  - "two" → ["fox"]
  - "2" → ["blue fox"] (JSON case)
  - "2" → ["kites"] (XML case)
  - "Two cups" → ["cups"]
- Planner illustrations (`requirement_planner.py:1242-1312`): the COUNT text "three" is bound to the entity "three red tulips".
- So the grammar needs an empty ENTITY slot (the subject comes from the binding), and it must handle a leading numeral inside the entity that equals the count.
- Edit path (`visual_composition.py:720`, `visual_verifier._validate_observation_output:1220`): there are no count_entities. Under the invariant every edit COUNT becomes `unverifiable` (PM decision pending user review).
- Design (decided):
  - Status: `claim is None` → unverifiable.
  - The reply must agree with the claim.
  - The application compares (`admits`).
  - `typed` = the claim agrees and the I2 readers agree.
  - F4 needs typed plus the English 278 grammar.
  - Relative kinds (MORE/FEWER, `target`) and the denylist detectors (`reads_relative`, `reads_digit_range`) are removed; attempt 4 adds relative forms.
- Allowlisted particles:
  - ja: が, は, を (entity-first); の (numeral-first).
  - ko: 이, 가, 은, 는, 을, 를 (entity-first); 의 (numeral-first).
  - zh: 的 (numeral-first).
  - Not allowlisted: ko 만 도 씩 과 와; ja も に.

### Progress log (session 3)

- Inventory, more items:
  - R3-E2E: "…containing exactly three green apples." (`configs/evaluation/r3-e2e-generation-plan.example.json:22`).
  - sprint4 (edit): "The lakeside house remains two stories tall." (`sprint4-cases.yaml:103`) and "Exactly eight adults remain present and …" (`:438`) become unverifiable. "Exactly three children are present." (`:226`) stays verifiable with "are present" allowlisted as the English existential predicate.
  - Planner illustration "two" bound to "two potted ferns" (`requirement_planner.py:1266`).
  - Tag plan "count:2 horses" bound to "horse" (`test_generation_count_reseed.py:52`).
- Design refinements (decided):
  - Object particles を/을/를 are NOT allowlisted: they imply a governing verb outside the excerpt.
  - ko 번, th ชุด are removed from the claim counters.
  - The character grammar runs only when the text holds a CJK, Hangul or Thai character.
  - Dashes are folded to "-" and "~" in `_normal`.
  - The noun refuses multiplier, scale, quantity, relative and absence words in all scripts, plus every comparison marker.
  - The I2 cross-check in `count_observation`: every reader value must be one of the claim's numbers.
  - `contradicts_text` is replaced by a claim cross-check.
- Next: write `count_claims.py` (public `GRAMMARS` for the test oracle), then `count_observation.py`, then the tests.

### Progress log (session 4)
- Done (code):
  - `count_claims.py` is rewritten as the allowlist grammar: public `Grammar`, `GRAMMARS`, `NON_TOTAL_WORDS`, `NON_TOTAL_MARKS`; `ClaimKind` is EXACT/AT_LEAST/AT_MOST/RANGE; `CountClaim.numbers()`. Removed: `reads_relative`, `reads_digit_range`, MORE/FEWER, `amount`/`target`.
  - Subject rule: a bound entity that cites a number ("three red tulips") admits only an EXACT claim of that number. Counter-stripped readings pick the bare noun.
  - `count_observation.py`: status = `_agreeing_claim` (claim, `claim_agrees`, no `contradicts_claim`) + reply MATCH + `claim.admits`; `is_typed` = agreeing claim + `application_count == requested`. `contradicts_text` is replaced by `contradicts_claim(text, claim)`.
- Probes (`.tmp/r3-count-reading/probe1.py`, `probe2.py`): every gold, N1, N2 and N3 row behaves as expected; M3 `numeral_prefix("ko", "둘째 고양이")` is None.
- Coverage limit found: the ru reader reads only nominative numerals, so "не менее трёх кружек" (genitive) is unverifiable.
- Next: update the tests in test_count_claims, test_count_reading_classes, test_count_observation and test_count_numerals. The decided changes:
  - ja object-particle rows become が/は;
  - rows without entities become untyped/U;
  - `reads_relative` rows become claim-None + U;
  - the R3 double uses `GRAMMARS`/`Grammar`.
  Then add the N1/N2/N3/M3 and gold tests and the Hypothesis grammar properties (a new file `test_count_claim_grammar.py`), then run the focused suites.

### Progress log (session 5)
- Done:
  - `test_count_claims.py` and `test_count_reading_classes.py` are updated to the new API, and the attempt-3 classes are added: N1 dashes, unlisted dashes and claim-less texts; N2 multipliers in 13 languages; N3 in `_RELATIVE_TEXTS`; M3; P3; the inventory gold and unread rows. 521 tests pass.
  - Grammar addition: spaced languages en, id, ru, de, es, pt and it now get `at_end` = their after-numeral forms ("dos tazas o más").
- Inventory sources (file:line):
  - `planner_heldout_wp13.json:85, 173, 473, 543, 564, 627`;
  - `requirement_planner.py:1250, 1266`;
  - `r3-e2e-generation-plan.example.json:22`;
  - `sprint4-cases.yaml:103, 226, 438`;
  - `test_generation_count_reseed.py:52`.
- Next:
  - `test_count_observation.py` and `test_count_numerals.py` (`contradicts_text` becomes `contradicts_claim`; entities);
  - then plumbing, attestation, fix282, reseed and the Hypothesis file;
  - then lint, mutants, the task-file attempt-3 section and cleanup.

### Progress log (session 6)
- Done:
  - `test_count_attestation.py`: `counted_result` takes `entities=("apples",)` (test-only, standing for a verifier request that carried the binding). The G1 and H1 texts assert an untyped honest reading and G17 for a forged typed one. "2 apples on the table" now keeps G17 (decision f). A `no_bound_entity` G17 case is added.
  - `test_count_numerals.py`: `contradicts_text` is replaced by `contradicts_claim` with an exact claim.
  - `test_count_observation.py`: the typing and status tables gain an entity column and a no-entity U assertion; the properties pass entities; the attestation tests use single-entity readings.
- Residual (a): the edit wire never carries `count_text`/`count_entities` (`visual_verifier.py:1220`), so every edit COUNT is U and F4 cannot attest in production. Left unchanged as a PM decision.
- Next:
  - the remaining `test_count_observation.py` lines 661, 669, 712 and `_assemble` (count_entities), and :902;
  - then run the count suites, fix the reseed (12 failures) and fix282 suites, write the Hypothesis file, and finish with lint, mutants, the attempt-3 section and cleanup.

### Progress log (session 7)
- Found: a complete structured-tags ledger is used as-is in production (`requirement_planner.py:639-649`), and its COUNT tag never gets `depends_on` (each tag is its own segment; `requirement_ledger.py:1064-1073`). So every tags-prompt COUNT is U on generation, F2 never reseeds it, and such a job never passes. The session-3 inventory row "count:2 horses bound to horse" was wrong.
- Blast radius before the fix: 109 downstream failures in 19 suites. All expected the default fixture `PROMPT_TAGS` (with `count:two horses`) to pass.
- **PM decision pending user review (i).** Conservative and reversible:
  - Source keeps the brief's invariant: an unbound count is U.
  - The shared fixture `PROMPT_TAGS` replaces its incidental count tag with `attribute:brown mane`.
  - Count paths run on `count_ledger()`, a new double in `generation_acceptance_doubles.py`: the real planner-payload binder with a scripted reply, giving "Two horses with black fur." with the COUNT bound to "horses".
  - Alternative for the PM: a later ledger task binds tags counts, for example with explicit tag syntax.
- Done: `generation_acceptance_doubles.py` (`PROMPT_TAGS`, `COUNT_PROMPT`, `COUNT_ITEMS`, `count_ledger`). `test_generation_count_reseed.py` pipeline runs now use `plan_override` with `count_ledger()` and the `COUNT_PROMPT` submission.
- Next:
  - reseed `_verdict` helpers;
  - `test_count_observation` live surplus;
  - the count-specific uses in `test_generation_acceptance.py:195, 1110, 1747` and `test_generation_verification.py:160`;
  - rerun the 19 failing suites (list: `test_generation_{acceptance,verification_escalation,correction_stage,pipeline_failures,verification,run,pipeline,count_reseed,correction_lifecycle,n_bound,jobs_api,pipeline_gemini,http_client}`, `test_dino_identity_client`, `test_r3_e2e_generation_http`, `test_plural_decision_codec`);
  - then the Hypothesis file, lint, mutants, the attempt-3 section and cleanup.

### Progress log (session 8)
- Done: the reseed `_verdict` helpers, the live surplus test, the count uses in `test_generation_acceptance.py` and `test_generation_verification.py` (a default ledger has no COUNT, so the call uses V01; a new `count_ledger()` test asserts V02). The 16 generation suites: 823 passed, 1 pre-existing failure (`test_plural_decision_codec::test_sibling_stored_byte_decoders_refuse_deep_nesting_with_their_error_class`, which fails identically on HEAD). Count and fix282 suites: 1136 passed. All changed files are LF.
- Next: write `tests/unit/test_count_claim_grammar.py`. Its oracle enumerates the grammar from the public `GRAMMARS` tables with a numeral placeholder; it does not parse. Then fix the `count_claims.py` docstring (the exact char-grammar lines and the kind-agreement rule). Then the hash, golden and depth suites, lint, mutants (including M3), the attempt-3 section and cleanup.
- Session 8, continued: wrote `tests/unit/test_count_claim_grammar.py` (67 tests pass under `ci`). Finding F-A3-1 (P1, reproduced): a sign glued to a non-English word numeral vanished, because `phrase_value` reads letter runs. "<deux chats" read as EXACT 2, and so did "deux 2 chats" and a bound entity "<deux chats". Class fix: `count_claims._NUMERAL_WORD` (letters, or letter runs joined by hyphens) is now required in `_spaced_value`. It covers the claim side and the subject side. The regression tests are in the new file. Oracle exclusion: Korean "최소한" (its 한 is a numeral before a counter). The `explore` run is in progress. Next: lint, mutants, the attempt-3 section, cleanup.

### Progress log (session 9)
- Explore profile (six count files, `-n 2`): 906 passed. Lint fixed: `ruff check` and `ruff format --check` clean on src, tests and scripts; flake8 clean; mypy `Success: no issues found in 275 source files`. `NON_TOTAL_*` built by a new `_vocabulary` helper (SIM905); the Thai leads were split for flake8 (it counts code points; ruff measures width). Focused run (20 files: count, fix282, generation acceptance/reseed/verification/n_bound, observation_verify, visual_verifier, hash scopes, golden, depth): 1602 passed. N087 lines 54-61 and the notes index were updated, since they contradicted attempt 3.
- Mutants 1-10 (`.tmp/r3-count-reading/mutants.py`): six killed (M1 Korean ordinal, M2 minus dash, M5 `_NUMERAL_WORD`, M6 entity number, M9/M10 range order). Four survived. M3 (`_merge` disagreeing kinds) and M4 (`_one_subject` several subjects) are test gaps, so deterministic tests are being added. M7 (`contradicts_claim` off) is equivalent: a probe found no allowlisted marker that any reader reads as a numeral, and `_noun_ok` requires numeral-free nouns. M8 ("dozen" removed) is equivalent because the English reader refuses "dozen". However, 105 words and 55 marks are guarded only by the table, so an independent test-side list is being added.
- Next: those tests, re-run M3/M4/M8b ("extra"), then the attempt-3 report, then cleanup.
- Session 9, continued:
  - Added three groups of tests:
    - `test_markers_of_two_kinds_make_a_claim_unreadable` (13 languages);
    - `test_bound_entities_of_two_subjects_read_no_claim` (7 cases) and `test_one_subject_bound_twice_reads`;
    - `test_a_non_total_word_in_the_bound_entity_reads_no_claim` (an independent test-side list, 13 languages).
  - The 34 new tests pass.
  - Re-ran M3, M4, M8b ("extra" removed) and M8c ("ずつ" removed): all four are killed.

### Attempt-3 report

**Invariant (stated before code, decision 130).** A COUNT requirement is compared to an observed count only when `count_claims.read_claim` reads the WHOLE text as one total-count claim in the closed grammar of one language. Only then can it pass or be typed. The grammar (see the module docstring) allows:
- allowlisted exact, at-least and at-most forms, which must agree;
- one numeral, or one range: allowlisted dashes or a word pair, with low before high;
- an optional allowlisted counter;
- the noun of the one bound ENTITY. An entity citing a number admits only that exact claim. No multiplier, scale, quantity, relative or absence word is allowed;
- allowlisted neutral tokens only.

Every other text is `unverifiable` on every path: strict, lenient, attestation, generation and edit. The VLM reply can only demote:
- the claim must agree with the reply's form and number;
- the application does the comparison (`admits`);
- any other numeral a reader finds is a contradiction.

**Review findings closed.**

| Finding | Class fix | Pinned by |
|---|---|---|
| N1: a text with no claim passed; the dashes U+2212, U+2010 and U+2012 were not read | The status and `typed` require an agreeing claim (`count_observation._agreeing_claim`). After NFKC the dash set is closed (`_DASHES`, `_TILDES`, `_SPACED_DASH`); unlisted dashes read nothing | `test_n1_*`, P1/P2, M2 |
| N2: multiplier entities | `NON_TOTAL_WORDS`/`NON_TOTAL_MARKS` apply on both the claim side and the subject side. Every reader must also read the noun as numeral-free and complete (`_noun_ok`) | `test_n2_*` (13 languages), `test_a_non_total_word_*`, M8b, M8c |
| N3: relative forms and their siblings | No relative kind exists. Every relative or additive form is outside the grammar in all 13 languages | `_RELATIVE_TEXTS`, P2 |
| M3: Korean ordinal mutant | `test_m3_a_korean_ordinal_or_multiple_is_no_numeral_prefix` ("둘째 고양이" and siblings) | M1 killed |
| F-A3-1 (found in self-review, P1, reproduced): "<deux chats" read as EXACT 2 | `_NUMERAL_WORD`: non-English numeral words must be letters only, on both the claim side and the subject side | glued-sign tests, P3, M5 |

**Inventory of real COUNT texts** (a `read_claim` probe on the attempt-3 bytes):

| Source | Text, bound entity | Path | Result |
|---|---|---|---|
| `planner_heldout_wp13.json:85` | "Ba chiếc đèn lồng", "đèn lồng" (vi) | generation | EXACT 3 |
| `:173` | "两只", "猫" (zh) | generation | EXACT 2 |
| `:473` | "two", "fox" (tags-portrait) | generation | EXACT 2 when the planner binds it; U on a tags ledger used as-is (decision i) |
| `:543`, `:564` | "2", "blue fox" / "kites" | generation | EXACT 2 |
| `:627` | "Two cups", "cups" | generation | EXACT 2 |
| `requirement_planner.py:1250`, `:1266` | "three", "three red tulips"; "two", "two potted ferns" | generation | EXACT 3; EXACT 2 |
| `r3-e2e-generation-plan.example.json:22` | "exactly three green apples" | generation | EXACT 3 if the planner binds "green apples"; U if it binds "apples" (the adjective is not a neutral token) |
| `sprint4-cases.yaml:103`, `:226`, `:438` | "remains two stories tall"; "Exactly three children are present."; "Exactly eight adults remain present and …" | edit | U: the edit wire has no binding (decision a). With a binding, only `:226` would read |

Coverage:
- Real generation texts: en 6 of 7 always read (the 7th depends on the planner's binding); vi 1/1; zh 1/1.
- Edit texts: 0/3.
- The other ten languages have no real COUNT text in the repository; only the tests cover them.

**Tests.**
- New file `tests/unit/test_count_claim_grammar.py`, with 101 tests. Its oracle enumerates every shape from the public `GRAMMARS` tables (`#` stands for the numeral). It contains:
  - P1: a random token sequence reads exactly when its shape is enumerated;
  - P2: inserting a non-allowlisted token makes the text unreadable;
  - P3: a sign glued to any token makes it unreadable;
  - regression tests, kind-agreement tests, one-subject tests, the non-total list and an oracle-assumption guard.
- Updated suites: `test_count_claims`, `test_count_reading_classes`, `test_count_observation`, `test_count_numerals`, `test_count_attestation`, `test_count_entities_plumbing`, `test_generation_acceptance`, `test_generation_count_reseed`, `test_generation_verification`, and the `generation_acceptance_doubles` (`count_ledger`).

**Runs.** All went through `test_slot.py` with the project `.venv`, `-n 2` and scratch under `.tmp/r3-count-reading/`:

| Run | Result |
|---|---|
| `explore` profile over six count files | 906 passed |
| Focused run over 20 files: count, fix282, generation acceptance, acceptance config, reseed, verification and n_bound, `observation_verify`, `visual_verifier`, `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_json_depth`, `test_r3_depth_attempt2`, `test_r3_depth_attempt3` | 1602 passed |
| The 34 tests added afterwards | 34 passed |
| The 16 generation suites, earlier in attempt 3 | 823 passed, 1 failed |

The one failure, `test_plural_decision_codec::test_sibling_stored_byte_decoders_refuse_deep_nesting_with_their_error_class`, already existed and fails the same way on HEAD.

**Lint** (ruff 0.16.7, mypy 2.3.1, Python 3.12.10):

| Check | Exact output |
|---|---|
| `ruff format --check src tests scripts` | `823 files already formatted` |
| `ruff check src tests scripts` | `All checks passed!` |
| `flake8 src tests` | no output, exit 0 |
| `mypy` | `Success: no issues found in 275 source files` |

mypy ran before the Thai `leads` line was split; that split only changed the formatting.

**Mutants.** They ran on a scratch copy against the focused files only, with `-x -n 2`. Of 12 mutants, 10 were killed and 2 are equivalent.

| Mutant | Result |
|---|---|
| M1: Korean ordinal block off (`count_numerals.py:1388`) | killed |
| M2: U+2212 not a dash | killed |
| M3: disagreeing kinds merge (`_merge`) | survived; killed after the kind-agreement test was added |
| M4: several subjects admitted (`_one_subject`) | survived; killed after the one-subject tests were added |
| M5: `_NUMERAL_WORD` check off | killed |
| M6: the entity's number admits any kind | killed |
| M7: `contradicts_claim` off in `_agreeing_claim` | **equivalent** |
| M8: "dozen" removed from `NON_TOTAL_WORDS` | **equivalent** |
| M8b: "extra" removed | killed |
| M8c: "ずつ" removed | killed |
| M9: spaced range order off | killed |
| M10: char range order off | killed |

Why the two equivalent mutants are left:
- M7: a probe found no allowlisted marker, in any grammar, that any reader reads as a numeral, and `_noun_ok` requires numeral-free nouns. The guard stays as defence in depth against future vocabulary.
- M8: the English reader already refuses "dozen". A probe then found the words guarded only by the table (105 words and 55 marks), which led to M8b and M8c.

Attempt-2 mutant replays: `not_run`, superseded by the rewrite.

### Configuration impact and audit (attempt 3)

Configuration impact: none. No model, provider, path, device, resource, concurrency, timeout or lifecycle value changed. `count_entities` keeps its attempt-1 plumbing. In `generation_acceptance`, `observation_verify` and `visual_verifier` only the comments changed.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| `GRAMMARS` vocabulary: leads, after and at-end forms, ranges, counters, existentials, determiners, linkers, subject markers, endings | n/a (closed parser grammar) | P1/P2 properties, oracle guard | n/a | every text outside the grammar is U (P2) | protocol-bound |
| `NON_TOTAL_WORDS`, `NON_TOTAL_MARKS` | n/a | `test_n2_*`, `test_a_non_total_word_*` | n/a | the same tests | protocol-bound |
| `_DASHES`, `_TILDES`, `_SPACED_DASH`, `_PUNCTUATION` | n/a | `test_n1_*`, `test_count_reading_classes` dash tests | n/a | unlisted dashes are U | protocol-bound |
| `_NUMERAL_WORD`, `_CHAR_SCRIPT` (Unicode blocks of th, ko, ja, zh) | n/a | glued-sign tests, P3 | n/a | the same tests | protocol-bound |
| `_MAX_NUMERAL_WORDS`, `COUNT_VALUE_MAX` (unchanged) | n/a | existing tests | n/a | n/a | protocol-bound (parser limit) |
| Test vocabularies, fixtures, the `count_ledger` double | n/a | n/a | n/a | n/a | test-only |

No literal is classed `defect`.

### Research evidence (attempt 3)

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Which dashes does NFKC fold into the listed set? | `unicodedata`, Python 3.12.10 (project `.venv`) | experiment | Folded: U+2011 to U+2010, U+FE58 to U+2014, U+FF0D to "-", U+FF5E to "~". Not folded, so they stay unread: U+2015, U+2043, U+2E3A, U+30FC, U+2053 | experiment, pinned by tests |
| Does `str.isnumeric` match the I2 definition of a numeral? | same | experiment | `"两".isnumeric()` is False and `"二".isnumeric()` is True, so the oracle uses `add_counts.numeral_tokens` | experiment |
| Who calls `read_claim`? | `count_observation.py:209` (worktree) | raw | only `_agreeing_claim` | source-verified |
| How do the linters measure line width for Thai text? | ruff 0.16.7, flake8 (project `.venv`) | experiment | ruff measures display width and flake8 counts code points, so Thai lines are split explicitly | experiment |
| Grammar vocabularies of 13 languages | project knowledge of standard orthography; no network, no primary document | n/a | not reviewed by native speakers; every table is an unreviewed assumption | assumption |

### Stale evidence

- Hash-scoped bytes changed in `count_claims.py`, `count_observation.py`, `generation_acceptance.py`, `observation_verify.py` and `visual_verifier.py`. `test_evidence_hash_scopes` passes; the PM refreezes the WP9 manifests.
- The count verdicts from attempts 1-2 are stale. Every text outside the grammar is now U: locative tails, several entities, no entity, edit COUNTs and tags COUNTs. No verdict became more permissive.
- Golden and depth fixtures are unchanged.

### PM decisions pending user review (conservative, reversible)

- (a) The edit wire carries no count binding, so every edit COUNT is U and F4 never attests on edits.
- (b) UNQUANTIFIED is U.
- (c) These neutral tokens are excluded: を/을/를, 만/도/씩, 번, ชุด.
- (d) Several distinct bound entities give U.
- (e) Possessive determiners are excluded.
- (f) Locative tails are U.
- (g) An entity citing a number admits only that exact claim.
- (h) The spaced languages accept trailing at-least and at-most forms.
- (i) Structured-tags ledgers never bind COUNT, so tags counts are U. `PROMPT_TAGS` lost its count tag, and the count tests use `count_ledger()`.

### Residuals

- Relative forms need the source count; that is attempt 4.
- Numeral homographs (vi "ba lô") demote to U.
- The ru genitive is not read ("не менее трёх кружек").
- The grammar oracle knows no ko or th word numerals and leaves out "최소한"; the tracked tests cover them.

### not_run

| Item | Reason |
|---|---|
| Full suite and CI | PM-owned |
| Live VLM, GPU and network | out of scope |
| The 12 generation suites outside the focused run, after the `_NUMERAL_WORD` change | the change only narrows non-English word numerals, the English branch returns before it, and those suites use "Two horses" or digits |
| A second mypy run | the only later change was the formatting-only Thai split |
| Native-speaker review | not available |
| Attempt-2 mutant replays | superseded by the rewrite |

### Handoff (attempt 3)

- **Current status:**
  - The allowlist grammar is implemented and tested on CPU.
  - ruff, flake8 and mypy are clean.
  - Of 12 mutants, 10 are killed and 2 are equivalent.
  - N087 and the notes index are updated.
  - Nothing is committed; the PM commits.
- **What was already done:**
  - the redesign;
  - N1, N2, N3, M3 and F-A3-1;
  - the inventory and the property file;
  - the explore run, the focused run, lint and mutants;
  - the docs. Scratch was removed. The kept cited reports in `.tmp/r3-count-reading/` are the mutant runners and results, `explore.txt`, `focused.txt`, `inventory.py` and `probe_m7.py`/`probe_m8.py`.
- **What the next agent must do:**
  - The PM commits.
  - The PM decides whether a fresh delta review of the attempt-3 grammar takes place (the review rounds are used up).
  - The PM answers decisions (a) to (i).
  - Attempt 4 (relative forms against the source count) has not been started.
- **What must not be repeated:**
  - the explore run, the focused run and the mutants above on these bytes;
  - re-adding a denylist, or a "strict rule" fallback for texts that are not read;
  - resolving homographs by language;
  - using `str.isnumeric` as the definition of a numeral.

## Attempt 4 (edit-path count binding, source count and typed M − k, multilingual T2; decisions 298d, 302b, 302c)

Implementer `opus-countread-a4` (Claude Opus 5.5, effort xhigh), worktree `.tmp/worktrees/r3-count-reading-a4`, base `180c7e91`.

### Progress log (session 1)

- Read: both a3 re-reviews (I-1, F-A3-REV-01..03, P3-1..3), decisions 298-302, `count_removal.py`, `count_observation.py`, `observation_verify.py`, `visual_verifier.py` (request input, `_validate_observation_output`), `visual_composition.build_visual_verification_request`.
- Findings so far: `build_visual_verification_request` already receives the bound `reviewed_plan` (its `plan.requirements` carry `depends_on`), so the edit binding can be derived there from the plan, not from free text. `VerificationRequirementInput` refuses `count_entities` without `count_text` (tracked test), so edit COUNT rows with a binding set `count_text = text`; unbound rows stay off the wire (hash unchanged). G17 blanket exit: `reviewed_placement.stored_plan_has_uncounted_removal`, called from `candidate_coordinator.py:1491` and `reviewed_placement.py:1798`.
- Next: read G17 and the source-count options; write the invariant; implement binding, `_requested_k` fix, M − k, T2 grammar, P3s; tests; lint; mutants.

### Progress log (session 2)

- Baseline (`test_count_removal*.py`, `-n 2`): 73 failed, 67 passed (all `count_removal_count_untyped`). After `observe_count(..., bound)` at `count_removal.py:261`: 1 failed, 139 passed; the remaining failure is `Remove zwei of the cups` (a3 reads "zwei" as 2, giving `count_mismatch` instead of `untyped`). The per-language T2 grammar (one language per reading) makes it `untyped` again without changing the test.
- **Invariant (pre-mortem, fail-closed allowlist):** a count check is typed, and so can keep `satisfied`, set F2 k or attest F4, ONLY when (1) the application reads the WHOLE text with one closed per-language grammar (total: `read_claim`; change: new `read_change`); (2) the counted noun is bound by id: a COUNT row → its ledger ENTITY `depends_on`; a T2 row → the edit's own count region `sam_text`; (3) every numeral of the text equals the one read number (`application_count`); and (4) the reply's form and number agree. A change is typed only with an integer SOURCE count M from the same call, M ± k in 0..`COUNT_VALUE_MAX`, and the candidate count must equal M ± k. Anything else is `unverifiable`; the reply can only demote.
- **Design (PM decision pending user review: source count inside the existing verification call):** the edit verification call that already sends SOURCE and CANDIDATE asks `source_counted` on the rows whose change the application reads (`count_source` on `VerificationRequirementInput`, which is off the wire when False, so hashes stay the same). This avoids a second VLM call and leaves the pass scheduler untouched. New revisions V06/V07 apply only to calls that ask a source count. `CountObservation` gains `source` and `change`, both left off the wire when `None`. F4 `_count_attested` replaces the blanket `stored_plan_has_uncounted_removal` refusal with a typed M − k match per T2 removal, where k must equal the plan's `selection_count` and M > k. `authorization_requires_final_count` keeps it, so G17 is still required and only a typed attestation lifts it. Not done: a cross-check of the verifier's M against the SAM or selection M (a residual).

### Progress log (session 3)

- Change grammar design (fixed): `count_claims.read_change(text, bound_entities) -> int | None` returns the signed change (−k removal, +k addition). It uses closed per-language templates (`CHANGE_FORMS`; slots: literal alternatives, with "" meaning optional, `NUM` and `ENT`). ENT is the one bound subject noun (`_one_subject`; a subject citing its own number refuses), with the optional counter before it for spaced scripts. NUM is a reader numeral or a closed per-language article "one" (`_ONES`: de ein/eine/einen/eines, es un/una/uno, pt um/uma, it un/una/uno, fr un/une, ru одну/одна/один/одно), and must be at least 1. The whole text must give exactly one distinct signed value across languages.
- I2 and I1 live in `count_observation.application_change`: `read_numerals` must be complete and every value must equal |change| (empty only for an article "one"), and a text that also reads as a total (`read_claim`) refuses. T2 in `_requested_k` and `_removal_phrase` use it, with the bound entity `(region.sam_text,)`.
- Observation: `CountObservation.source` and `change` are allowed only with form RELATIVE. Direction and delta come from `compare_count(EXACT, M + change, observed)` when the target is in 0..MAX, else UNKNOWN. A relative row is typed only when `requested == |change|` and source and observed are present.
- F4 (`candidate_coordinator.py:1491`, `:1543`): T2 removals and relative COUNTs attest through a typed relative MATCH; `authorization_requires_final_count` stays unchanged.

### Progress log (session 4)

- Done, not yet linted:
  - `count_claims.read_change` and `CHANGE_FORMS`/`_ONES`, plus the P3-1 explicit-exact rule (`_marked` triples, `_merge(explicit_exact=)`). The grammar oracle `_agree(explicit=)` is updated, and the 101 grammar tests pass.
  - `count_observation`: `application_change`, `expected_total`, `compare_observation`, `CountObservation.source/change` (`exclude_if` None), a relative `observe_count(source=)`, a relative branch in `count_check_status`, and `attested_change` (F4).
  - `count_removal` T2 now uses `application_change(text, (sam_text,))`; `_REMOVAL_VERBS`/`_PARTITIVES` are dropped. 140/140 pass, "zwei" included.
  - `observation_verify`: `sources` (row indexes) on `asks_count`/`asks_source`/`edit_revision`/`verification_schema`/render; V06/V07 (`SOURCE_COUNT_*`); `_SOURCE_COUNT_KEYS`; `SOURCE_COUNT_SYSTEM_TEXT`; assembly `count_sources` (ids); `_check_sources` (edit only, not NEGATIVE).
- Next:
  1. `visual_verifier`: `count_source` on `VerificationRequirementInput` (validator: `count_text`/`count_entities` on a non-COUNT, non-NEGATIVE row only with `count_source`); `build_observation_call` sources and system text; `_validate_observation_output` passes `count_entities` and `count_sources`; docstring at :105; generation refuses `count_source`.
  2. `verification_contracts`: the Literal gets V06/V07; `RequirementCheck` makes a satisfied RELATIVE need typed + MATCH.
  3. `count_removal.count_bindings(plan)`: COUNT → `depends_on` ENTITY texts; T2 → `(sam_text,)`. `visual_composition` sets `count_text`/`count_entities`/`count_source`.
  4. `reviewed_placement.stored_uncounted_removals`, then F4 `_count_attested`.
  5. Tests, lint, mutants, report.

### Progress log (session 5)

- Done, not yet linted: next steps 1-4 of session 4. Step 4 changed: there is no `reviewed_placement` helper. Instead, `count_removal._bindings` is one core with two adapters: `count_bindings(AuditPlan)` for the verifier request and `stored_count_bindings(dict)` for F4. That way F1 and F4 bind the same way. A T2 binding needs `application_change == -selection_count`. F4 requires every edit on a count region that names no COUNT to be a bound T2, and requires `count_ids | removals` to be non-empty and all matched.
- Focused run: 426 passed. The one failure is the `COUNT_REVISIONS` set test, which now has V06/V07 and is updated.
- F4 also requires `prompt_revision` in `observation_verify.SOURCE_REVISIONS` (V06/V07) whenever a T2 or relative attestation is needed. Stored region `selection`/`sam_text` are read with `.get`; absent means not a count region or unbound, which is fail-closed.
- Next: a new test file `tests/unit/test_count_relative.py` covering `read_change` in 13 languages with negation, mixing, the entity's own number and two numbers; `application_change` I2; the relative `CountObservation`/`count_check_status`/`attested_change`; V06/V07 schema, render and assembly; the `count_source` validators; `count_bindings`/`stored_count_bindings`; and Hypothesis properties. Then F4 T2 and relative cases in `test_count_attestation.py` (a T2 plan names `q1`, kind attribute, region `sam_text` "cups"; result provenance V06). After that: lint, mutants, report.

### Progress log (session 6)

- Source edits made:
  - The stale comment on `CountBound.RELATIVE` is fixed.
  - The relative branch of `count_check_status` and `attested_change` now also requires `type(observed) is int`. This is hardening: a bool forged in memory compared equal to 1.
  - The `reviewed_placement` docstrings of `stored_plan_has_uncounted_removal` and `authorization_requires_final_count` now say that F4 attests T2 only through the typed M − k reading.
- Design check: the blanket T2 exit (`stored_plan_has_uncounted_removal`) still makes the final count required. The typed M − k reading replaces it only through F4 `_count_attested`, which lifts G17 at `candidate_coordinator.py:900-906`. Manual review still counts by hand.
- Next: write `tests/unit/test_count_relative.py`, including an end-to-end `verify_live` of an edit request with a `count_source` row via `RecordingTransport` (from `test_visual_verifier`). Then add the F4 T2 and relative cases in `test_count_attestation.py`, and update the stale `counted_result` docstring ("the edit wire carries none yet").

### Progress log (session 7)

- Done: `test_count_relative.py` and the F4 T2/relative block in `test_count_attestation.py` (200 passed). The wider focused run (16 files) gave 999 passed and 1 failed: `test_vlm_diagnostic::test_planner_audit_and_verification_validators_share_one_contract`. It also fails on base `180c7e91` (an archive copy, run once): the diagnostic `verification_stage` (an edit-path SOURCE+CANDIDATE call) passed no bound entities, so I3 left its COUNT untyped.
- Fix (in the sweep): `vlm_diagnostic.verification_stage` now binds each COUNT to its ledger `depends_on` ENTITY texts and reads the SOURCE count for a change text (V06, `SOURCE_COUNT_SYSTEM_TEXT`).
- Test: the stale `accept` assertion is split, not weakened. The unbound "with exactly two tails" now gives review, untyped; the same reply bound by id to an ENTITY "tails" gives accept. A new relative diagnostic test checks that 3 + 2 = 5 accepts and 4 goes to review. Diagnostic + hash scopes + WP12 + WP9: all pass.
- Lint: ruff format, ruff check and flake8 are clean after fixes (format, import order, SIM300, RUF001 fullwidth written as `\uff..` escapes). mypy on `src` (the CI scope, `pyproject files`) is clean on win32 and linux. Test files are outside the mypy scope.
- Residual found: `read_claim` refuses planner excerpts with a leading connector ("with exactly two tails"), which is fail-closed; a closed per-language connector list would need a separate task.
- Running: 11 mutants (`.tmp/r3-count-reading-a4/mutants.py`). Docs started: `prompts/README.md` V06/V07 row; `docs/verification.md` binding/SOURCE-count bullet and F4 relative/T2 bullet. Next: the stale numerals bullet, the N087 note and `implementation-notes.md`, the Attempt-4 report, cleanup.

### Attempt-4 report

**Invariant (pre-mortem, session 2; fail-closed allowlist).** A count check is typed (it keeps `satisfied`, sets the F2 k or attests F4) only when four things hold:
- I1: the application reads the WHOLE text with one closed per-language grammar, `read_claim` for a total or `read_change` for a change. The reply only demotes.
- I2: every numeral in the text equals the one number read.
- I3: the counted noun is bound by plan id.
- The reply's form and number agree.

A change is typed only with an integer SOURCE count M from the same call. It passes only when CANDIDATE shows M + change in 0..`COUNT_VALUE_MAX`. Anything else is `unverifiable`.

**Scope delivered.**

| Item | Result | Pinned by |
|---|---|---|
| 1 Edit binding (blocking) | `count_removal._bindings` is one core with two adapters: `count_bindings(AuditPlan)` for the F1 request (`visual_composition.py:719`) and `stored_count_bindings` for F4 (`candidate_coordinator.py:1499`). A COUNT binds to its `depends_on` ENTITY texts. A T2 binds to `(sam_text,)` only when the edit has exactly one REMOVE owner and one non-COUNT, non-NEGATIVE requirement with `application_change == -selection_count`, and no second region binds it. The 73 `count_removal_count_untyped` failures pass with no assertion changed | `test_the_audit_plan_binds_*`, `test_the_stored_plan_binds_*`, `test_property_every_binding_comes_from_plan_ids`, `test_count_removal*.py` |
| 2 Source count and typed M − k (302c) | `count_source` row and V06/V07 revisions; `source_counted` comes before `counted`. `CountObservation.source/change` are relative-only. F4 attests a T2 only when `attested_change == -k` and M > k, and a relative COUNT only through `attested_change`, both on `SOURCE_REVISIONS`. G17 (`stored_plan_has_uncounted_removal`) still requires the final count; only the typed F4 reading lifts it | `test_count_relative.py`, the T2/relative block of `test_count_attestation.py`, `test_property_a_relative_pass_shows_typed_source_plus_the_read_change` |
| 3 Multilingual T2 | `read_change` with `CHANGE_FORMS`/`_ONES` covers removals and additions in en vi id ru de es pt it fr zh ja ko th | `test_a_removal_reads_as_minus_one_in_every_language`, `test_an_addition_reads_as_plus_two_in_every_language`, `test_a_text_without_one_typed_change_is_refused` |
| 4 P3s | "exactly two or more" reads no claim (`_marked`, `explicit_exact`). x1 and x2 are killed by tracked tests. The `count_entities` comment at `visual_verifier.py:107-110` is fixed. Russian oblique comparatives are a residual | `test_an_exact_marker_with_an_open_end_reads_no_claim`, `test_an_entity_that_states_a_number_binds_only_that_number`, `test_an_entity_carrying_a_comparison_mark_reads_no_claim` |
| Hypothesis | Binding: no COUNT is typed without a ledger-bound entity. M − k: a pass needs a typed source and candidate with candidate == M + change. Plus: every binding comes from plan ids | `test_property_no_count_is_typed_without_a_bound_entity`, `test_property_a_relative_pass_*`, `test_property_every_binding_*` |

**Sweep table** (every edit-path count call now passes bound entities):

| Call site | Path | Binding source |
|---|---|---|
| `count_removal.py:191`, `:243`, `:253` (`_requested_k`, `_removal_phrase`) | F2 T1/T2 | `(region.sam_text,)` or the ledger ENTITY |
| `count_removal.py:303`, `:322` (`_bindings`) | F1 request and F4 | plan `depends_on` / `sam_text` |
| `observation_verify.py:507`, `:515` (`_counted`) ← `visual_verifier.py:1240` (edit: `_count_entities` + `count_sources`), `:1312` (generation) | F1 | request row `count_entities`/`count_source` |
| `generation_acceptance.py:640` | generation | `bound_entities` (attempt 3) |
| `vlm_diagnostic.py:1684`, `:1743-1744` (`verification_stage`) | diagnostic edit call | ledger `depends_on` (fixed this attempt; it failed on base `180c7e91`) |
| `candidate_coordinator.py:1568`, `:1581` (`_count_attested`) | F4 | `stored_count_bindings` |

**Runs** (all through `test_slot.py`, project `.venv`, `-n 2`, import origin asserted, scratch `.tmp/r3-count-reading-a4/`):

| Run | Result |
|---|---|
| Base `count_removal*.py` | 73 failed, 67 passed |
| Wide focused run (16 files, including hash scopes, golden and depth) | 999 passed, 1 failed (the base `vlm_diagnostic` failure, fixed afterwards) |
| Diagnostic + hash scopes + WP12 + WP9, after the fix | 99 passed |
| Final bytes: `test_count_relative`, `test_count_attestation`, `test_vlm_diagnostic`, `test_count_claim_grammar`, `test_count_removal`, `test_count_removal_support` | 540 passed |
| Final bytes: `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_json_depth`, `test_r3_depth_attempt2`, `test_r3_depth_attempt3` | 301 passed, 1 warning (third-party starlette `BlockingPortal` deprecation) |
| `test_count_relative.py` after the A7 test | 107 passed |

**Lint** (ruff 0.16.7, mypy 2.3.1, Python 3.12.10):

| Check | Exact output |
|---|---|
| `ruff format --check` (changed files) | `15 files already formatted`; A7 delta: `1 file already formatted` |
| `ruff check` | `All checks passed!` (both runs) |
| `flake8` | no output, exit 0 (both runs) |
| `mypy` (CI scope `src`, `--platform win32` and `linux`) | `Success: no issues found in 277 source files` (twice) |

**Mutants** (scratch copy `mut/`, focused files, `-x -n 2`; report `.tmp/r3-count-reading-a4/mutants.txt`): 12 mutants, 12 killed. "rc=2" is pytest's `-x` exit under xdist; each run lists the FAILED test.

| Mutant | Result | Killed by |
|---|---|---|
| A1 F4 drops M > k | killed | `test_a_t2_reading_short_of_typed_m_minus_k_keeps_g17[source_not_above_k]` |
| A2 F4 drops the SOURCE revision check | killed | `…[count_revision_without_source]` |
| A3 T2 binding takes any change, not −k | killed | `test_the_audit_plan_binds_t1_to_its_entity_and_t2_to_the_sam_target` |
| A4 `application_change` drops I2 | killed | `test_a_numeral_no_reader_reads_leaves_the_change_untyped` |
| A5 relative status drops the change re-read | killed | `test_a_forged_record_cannot_lift_a_relative_check` |
| A6 relative status drops candidate == M + change | killed | same |
| A7 `attested_change` drops the int guard | survived; killed after the forged-bool case (M = 2, total 1) and the `source=None, observed=None` case were added | same |
| A8 diagnostic drops the bound entities | killed | `test_planner_audit_and_verification_validators_share_one_contract` |
| A9 diagnostic never reads a SOURCE count | killed | `test_a_relative_diagnostic_count_reads_source_plus_its_change[5-accept]` |
| x1 entity's own number not checked | killed | `test_an_entity_that_states_a_number_binds_only_that_number[five red tulips-None]` |
| x2 comparison marks dropped from `_noun_ok` | killed | `test_an_entity_carrying_a_comparison_mark_reads_no_claim[…]` |

### Configuration impact and audit (attempt 4)

Configuration impact: none. No model, provider, path, device, resource, concurrency, timeout or lifecycle value changed. F4 stays behind `correction.review.automatic_count_pass`, which is absent in every profile, so the default is off. The new wire fields (`count_source`, `source_counted`, `CountObservation.source/change`) are protocol fields, not settings. They are off the wire when unset, so existing request hashes stay the same.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| F4 T2/relative attestation | `correction.review.automatic_count_pass` (existing) | existing config validator | absent (off) in every profile | `test_count_attestation.py` T2/relative block (`count_verified` on; refusals in `T2_DOUBTS`) | n/a (existing setting) |
| `CHANGE_FORMS`, `_ONES` (13-language change grammar) | n/a (closed parser grammar) | per-language and refusal tests, Hypothesis | n/a | `test_a_text_without_one_typed_change_is_refused` | protocol-bound |
| `OBSERVATION_VERIFY_V06/_V07`, `SOURCE_REVISIONS`, `source_counted`, "more or fewer than in SOURCE", `SOURCE_COUNT_SYSTEM_TEXT` | n/a (wire and prompt contract) | schema, render and assembly tests | `prompts/README.md` | `test_a_source_count_needs_a_bound_non_negative_row`, `test_generation_has_no_source_count` | protocol-bound |
| M + change bounds 0..`COUNT_VALUE_MAX` (unchanged) | n/a | `test_the_target_is_source_plus_change_in_range` | n/a | the same test | protocol-bound (parser limit) |
| `type(observed) is int` guard, M > k | n/a | A1, A7 tests | n/a | the forged-record tests | safety-bound (false-pass invariant) |
| Test vocabularies, fixtures, the diagnostic `accepting_verify_reply` double | n/a | n/a | n/a | n/a | test-only |

No literal is classed `defect`.

### Research evidence (attempt 4)

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Can a field stay off the wire when unset, keeping hashes stable? | pydantic 2.13.5 `fields.py:65`, `:133` (project `.venv`) | raw | `Field(exclude_if=callable)` excludes the field at serialization by value | source-verified, pinned by `test_an_unasked_source_count_stays_off_the_wire` |
| Does NFKC fold fullwidth Latin "ｏｎｅ"? | `unicodedata`, Python 3.12.10 | experiment | Yes: `read_change` folds it and reads −1. The numeral readers do not, so `application_change` refuses it (I2, fail-closed) | experiment, pinned by `test_a_numeral_no_reader_reads_leaves_the_change_untyped` (A4) |
| Who reads a count on the edit path? | worktree source at the call sites above | raw | the sweep table above | source-verified |
| Does a bool compare equal to an int count? | Python 3.12.10 | experiment | `True == 1`, which is why the int guard exists (A7) | experiment |
| Hypothesis API (`given`, profiles) | hypothesis 6.168.3 (project `.venv`) | existing project usage | the `ci` profile is derandomized | source-verified |
| Change vocabularies in 13 languages | project knowledge of standard orthography; no network, no primary document | n/a | not reviewed by native speakers | assumption |

### Stale evidence

- Hash-scoped bytes changed in:
  - `candidate_coordinator.py`, `count_claims.py`, `count_observation.py`, `count_removal.py`, `observation_verify.py`, `reviewed_placement.py`, `verification_contracts.py`, `visual_composition.py`, `visual_verifier.py` and `vlm_diagnostic.py`;
  - the scope lists of `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` and `qwen21_qualification`;
  - `wp9_gemini_diagnostic.py` and `wp10_vlm_live_requalification.py`;
  - `config.py` (it lists `candidate_coordinator`).

  `test_evidence_hash_scopes` passes. The PM refreezes WP9.
- Edit-path count verdicts from attempts 1-3 are stale. Bound edit COUNTs and T2 removals can now be typed, but only through the typed readings above; unbound rows are unchanged (U).
- Golden and depth fixtures are unchanged.

### PM decisions pending user review (conservative, reversible)

- (j) The SOURCE count is read in the existing edit verification call (V06/V07), not in a second VLM call. The pass scheduler is untouched.
- (k) The verifier's M is not cross-checked against the SAM or selection M; F4 trusts the typed verifier M with M > k.
- (i) is kept from attempt 3: structured-tags COUNTs stay unbound.

### Residuals

- No cross-check of M (see k).
- No native-speaker review of `CHANGE_FORMS`.
- These read as U (fail-closed):
  - Russian oblique comparatives;
  - French "d'entre les";
  - Italian elision;
  - fullwidth word numerals;
  - planner excerpts with a leading connector ("with exactly two tails").
- The full plan → `build_visual_verification_request` → F4 path for T2 is covered compositionally (bindings, request rows, assembly and F4 separately), not by one end-to-end test.

### not_run

| Item | Reason |
|---|---|
| Full suite and CI | PM-owned |
| Live VLM, GPU and network | out of scope; no paid calls |
| Hypothesis `explore` profile | reviewer's hunt (decision 130) |
| Native-speaker review | not available |
| mypy on `tests` | outside the CI mypy scope |
| A second mypy run after the A7 test | only a test file changed |
| Mutants A1-A6 and A8-x2 replayed after the A7 test | their targets did not change |

### Handoff (attempt 4)

- **Current status:**
  - Items 1-4 are implemented and tested on CPU.
  - Lint is clean.
  - All 12 mutants are killed.
  - The docs are updated: `docs/verification.md`, `prompts/README.md`, N087, the notes index and `implementation-notes.md`.
  - Nothing is committed; the PM commits.
- **What was already done:** binding, the SOURCE count and F4 M − k, the 13-language change grammar, the P3s, the diagnostic fix, the runs, lint and mutants above, and the docs. Scratch was removed. The kept cited reports are `.tmp/r3-count-reading-a4/mutants.py` and `mutants.txt`.
- **What the next agent must do:**
  - The PM commits and refreezes the WP9 manifests.
  - The PM assigns the review: two reviewers (high-risk false-pass work), with the Hypothesis `explore` hunt.
  - The PM answers (j) and (k).
  - The residuals are separate tasks.
- **What must not be repeated:**
  - the focused, golden, depth and hash-scope runs and the mutants above on these bytes;
  - binding a count by its free text;
  - asking the reply for the change;
  - lifting G17 without a typed M − k reading.

## Attempt 5 (fix round, decision 112: F-A4-1 / F-A4-REV-01 source-count cross-check, relative ADD, vi "bỏ", P3-a..d)

Implementer `opus-countread-a4` (Claude Opus 5.5, effort xhigh), same worktree, HEAD `a4698db3`.

### Progress log (session 1)

- Read both a4 reviews. Both report the same P2: F4 trusts the verifier M (bug class "a single reader is trusted for M"). The independent stored M is `support_request.evidence.plural_candidates[region_id].candidate_ids` (`reviewed_authorizations.py:263`, written at `correction_review_operator.py:1658-1675`, checked against the selection `visible_count` at `count_removal.py:548`).
- Next: read F4 `_count_attested`, `CountBinding` and the plural evidence; carry `region_id` in the binding; require verifier M == stored M; relative ADD stays U unless an independent typed source count is stored; vi "bỏ"; P3-a..d; tests, mutants, lint, report.

### Progress log (session 2): decisions before code

- **Relative COUNT has no id-bound stored M.**
  - Stored evidence: F4's payload `support_request.evidence` (`_EvidenceWire`, `reviewed_authorizations.py:251`) carries only `approved_placement_region_ids`, with no count.
  - The placement reply `visible_count` exists, but only in `PlacementProposal.evidence.reply_payload` (`reviewed_placement.py:164-227`, read by `_reply_counts` :1584). It names the group `object` text and parent-ledger indices, not the authorization plan's COUNT/ENTITY ids.
  - Decision: F4 refuses every relative COUNT. Residual: the missing evidence is an id binding from a stored audit-stage source count to the plan's COUNT and ENTITY ids.
- **Sibling found (same bug class).**
  - Attempt 4 made F1 `count_check_status` mark a relative COUNT SATISFIED on the verifier's own M. Baseline `180c7e91` marked it UNVERIFIABLE.
  - An ordinary plan (relative COUNT REMOVE on a non-count region) needs no final count (`authorization_requires_final_count`), so it would pass on a single reader.
  - Fix: `assemble_verification_payload` demotes a relative COUNT row (kind COUNT with a SOURCE count) to UNVERIFIABLE.
  - T2 rows keep their F1 reading; G17 always holds them until F4, and F4 cross-checks.
- **T2 cross-check.**
  - `CountBinding.region_id` names the count region.
  - The new helper `stored_removal_source(evidence, requirement_id, binding)` (count_removal) returns `len(plural_candidates[region_id].candidate_ids)` only when the `count_selection` requirement_id and k match. Anything else is None.
  - F4 requires the verifier `source` to equal it.
- **P3-b:** `expected_total` requires a total of at least 1 (a removal leaves at least one). F4's separate `source > k` clause is then redundant and is dropped.
- **P3-c:** in ru/de/es/pt/it/fr, a written "one" (an article or a word) reads as 1 only before a partitive ("eine der Tassen"). Digits still read.
- **vi:** bare "bỏ" is dropped from the verbs and "bỏ bớt" is added.
- **P3-d:** the wire value "V06" is stored (fixtures, MANIFEST), so only source names change. `LegacyVisualRevision` and `LEGACY_VISUAL_REVISION` in `verification_contracts`; the editor, planner and Claude-stage "V06" belong to other contracts and are left unchanged.
- **P3-a:** delete `_removal_phrase` and its test.

### Progress log (session 3): code done, verification next

- **Code done.**
  - `count_removal`: `region_id`, `stored_removal_source`, and the pure F4 T2 predicate `removal_attested` (the property tests the exact code F4 runs); `_removal_phrase` deleted.
  - F4: relative COUNT refused; T2 via `removal_attested`.
  - F1 demotion; `expected_total` total >= 1.
  - `count_claims`: vi verbs and `_PARTITIVES`.
  - P3-d rename (`visual_verifier`, `verification_contracts`).
- **Tests written** (attestation, count_relative, vlm_diagnostic). `test_count_attestation` passes (108).
- **Sibling probe (P3-c class, open for the PM).** en "remove one cups" and "add one more cups" still read -1 and +1.
  - Extending the partitive rule to en would make "remove one cup" unverifiable.
  - Kept out as a residual: the number is unambiguous and the noun is bound (review: harmless).
- **Next:** run the focused tests, mutants, lint, hash-scope/golden/depth, docs, report and cleanup.

### Attempt-5 report

**Result.** Items 1-4 are implemented and tested on CPU; nothing is committed.

- **F-A4-1 / F-A4-REV-01 (P2).** A T2 pass needs verifier M == the stored SAM M == candidate count + k for the same region, requirement and k:
  - `count_removal.stored_removal_source` revalidates `plural_candidates[region]` with `validate_json_bounded` at `MAX_STORED_JSON_DEPTH`;
  - `removal_attested` is the pure F4 predicate;
  - missing, malformed, other-region, other-requirement, other-k or different evidence keeps G17.
- **Relative COUNT.** F1 demotes the row to U (`observation_verify.py:590-598`) and F4 refuses it. No new call.
- **vi.** Bare "bỏ" is dropped; "bỏ đi", "bỏ bớt" and "loại bỏ" read.
- **P3-a.** `_removal_phrase` is deleted.
- **P3-b.** `expected_total` requires at least 1 left, the same rule as T2 M > k.
- **P3-c.** `_PARTITIVES`: a written "one" reads only before a partitive in ru de es pt it fr; digits are exempt.
- **P3-d.** `LegacyVisualRevision` and `LEGACY_VISUAL_REVISION` name the wire "V06".

**Tests added.**
- `test_count_attestation`: the reviewers' cases (stored 5 read 4, stored 4 read 3) and 12 more `STORED_DOUBTS`; `test_a_relative_count_never_attests`.
- `test_count_relative`:
  - the Hypothesis property "a T2 pass ⇒ verifier M == stored M == candidates, observed + k == M ≥ 2", with examples for the pass, the review case and a text-k ≠ k case;
  - `REFUSED` additions (vi bare "bỏ", agreement and partitive forms) and `STILL_READ` siblings;
  - `expected_total` (1, −1) → None;
  - the F1 demotion test;
  - `test_a_change_text_never_reads_as_a_total`.
- `test_vlm_diagnostic`: a relative diagnostic count is always "review".

**Checks** (run on a mutant-free tree; `-n 2` through `test_slot.py`):

| Check | Output |
|---|---|
| `ruff format --check` (11 changed .py) | `11 files already formatted`; after the depth fix, on `count_removal.py`: `1 file already formatted` |
| `ruff check` | `All checks passed!` (both runs) |
| `flake8` | no output, rc 0 (both runs) |
| `mypy src --platform win32` / `linux` | `Success: no issues found in 277 source files` each. Run twice: `count_removal.py` bytes changed after the first run |
| Focused + hash-scope + golden + depth (`test_count_relative`, `test_count_attestation`, `test_count_removal`, `test_vlm_diagnostic`, `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_json_depth`, `test_r3_depth_attempt2/3`) | first `1 failed, 750 passed` (`test_closed_capability_inventory`: the new parse was absent from the depth inventory) → bounded parse + manifest row → `751 passed, 1 warning in 167.32s` (warning not inspected) |

**Mutants.** Scratch copy, focused tests, `-x -n 2`. Script: `.tmp/r3-count-reading-a4/mutants_a5.py`; report: `mutants-a5.txt`. Under xdist `-x`, "error rc=2" plus a FAILED test means killed.

| Mutant | Result | Killing test |
|---|---|---|
| B1: T2 drops verifier M == stored M | killed | the T2 property |
| B2: stored M ignores the requirement id | killed | `STORED_DOUBTS[another_requirement]` |
| B3: stored M ignores k | killed | `STORED_DOUBTS[another_k]` |
| B4: T2 drops change == −k | survived, then killed | the property `@example` k=2, text_k=1 (added) |
| B5: F4 attests a relative COUNT | equivalent | `attested_total` is None for every change text (`test_a_change_text_never_reads_as_a_total`), and F1 already demotes the row |
| B6: `expected_total` allows 0 | killed | `test_the_target_is_source_plus_change_in_range[1--1-None]` |
| B7: F1 keeps a relative COUNT satisfied | killed | `test_the_assembly_keeps_a_relative_count_row_unverifiable` |
| B8: every written "one" refused (stricter direction, as run) | killed | ru `REMOVALS` |
| B9: a digit "one" needs a partitive | killed | `STILL_READ` ru "удали 1 чашку" |
| B10: vi bare "bỏ" reads | killed | `REFUSED` "bỏ một trong những cốc" |
| B11: a written "one" reads without a partitive | killed | `REFUSED` "ein Tassen mehr" (the first replay used "and True", a mislabelled stricter variant; corrected run is "and False") |
| B12: F4 drops the SOURCE revision check (A2 replay, target changed) | killed | `T2_DOUBTS[count_revision_without_source]` |

Attempt-4 mutants not replayed:
- A1: its target clause (`source > k`) was removed; B6 and the property cover the rule.
- A3-A9, x1, x2: targets unchanged.

### Configuration impact and audit (attempt 5)

Configuration impact: none.
- No model, provider, path, device, resource, concurrency, timeout or lifecycle value changed.
- F4 stays behind `correction.review.automatic_count_pass`, which is absent (off) in every profile.
- The cross-check reads already-stored evidence; no wire field changed.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| F4 T2 cross-check | `correction.review.automatic_count_pass` (existing) | existing config validator | absent (off) | `STORED_DOUBTS`, the T2 property | n/a (existing setting) |
| `_PARTITIVES` | n/a (closed grammar) | `REFUSED`, `STILL_READ` | n/a | the same tests | safety-bound (no false number read) |
| vi removal verbs | n/a (closed grammar) | `REFUSED`, `STILL_READ` | n/a | the same tests | protocol-bound |
| `expected_total` total ≥ 1 | n/a | `test_the_target_is_source_plus_change_in_range` | n/a | the same test | safety-bound (T2 M > k invariant) |
| `LegacyVisualRevision` "V06" | n/a (stored wire value) | provenance Literal | `prompts/README.md` | existing provenance tests | protocol-bound |
| `MAX_STORED_JSON_DEPTH` in `stored_removal_source` | n/a | `test_closed_capability_inventory` | n/a | the same test | protocol-bound (existing parser limit) |
| Test fixtures and vocabularies | n/a | n/a | n/a | n/a | test-only |

No literal is classed `defect`.

### Research evidence (attempt 5)

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Where is an independent T2 M stored? | worktree `reviewed_authorizations.py:263`, `correction_review_operator.py:1658-1675`, `count_removal.py` `parse_selection` (`visible_count == len(candidates)`) | raw | `plural_candidates[region].candidate_ids`, set by SAM, not by the verifier | source-verified |
| Is a relative COUNT's source count stored with ids? | `reviewed_authorizations.py:251` (`_EvidenceWire`), `reviewed_placement.py:164-227`, `_reply_counts` | raw | No. `visible_count` names the group text and parent-ledger indices, not plan COUNT/ENTITY ids | source-verified |
| Approval revalidation | `support_preview.py:122`, `:150` (strict `PreviewModel`); `json_depth.py:92` (`validate_json_bounded`), `:27` (`JsonDepthError(ValueError)`) | raw | The bounded parse is caught by the existing `except` | source-verified |
| Do `@example` cases run in the derandomized `ci` profile? | hypothesis 6.168.3 `core.py:183-249` | raw | Explicit examples are stored on the test and always executed | source-verified; B4 killed |
| vi "bỏ" = "put"; de/es article agreement | standard grammar; no primary document or network | n/a | not reviewed by native speakers | assumption |

### Stale evidence

- Hash-scoped bytes changed in `candidate_coordinator.py`, `count_claims.py`, `count_observation.py`, `count_removal.py`, `observation_verify.py`, `verification_contracts.py` and `visual_verifier.py`. No scope list changed. `test_evidence_hash_scopes` passes. The PM refreezes WP9.
- Depth fixture `tests/fixtures/r3_depth_inventory.json`: one BOUNDED row (`stored_removal_source`). Golden fixtures are unchanged.
- Attempt-4 F4 T2 and relative COUNT verdicts are stale: T2 now needs the stored M, and a relative COUNT is U.

### PM decisions pending user review (conservative, reversible)

- (k) is replaced by the cross-check.
- (l) A relative COUNT is at most U on every path. No new VLM or SAM call.
- (m) Vietnamese bare "bỏ" never reads a removal.
- (n) The partitive rule makes grammatical singular word forms U ("Entferne eine Tasse", "eine Tasse mehr"). This is a fail-closed coverage loss; the digit forms still read.
- (o) Open: whether to extend (n) to English. "remove one cups" still reads −1; extending it would make "remove one cup" U.
- (j) and (i) are kept.

### Residuals

- **Relative COUNT.** The missing evidence is a stored audit-stage SOURCE count bound by id to the plan's COUNT and ENTITY ids. A placement `visible_count` carries the group text only.
- **Native-speaker review.** None yet for `CHANGE_FORMS`, `_PARTITIVES` or the vi verbs.
- **English.** "one cups" (o).
- **Attempt-4 U forms.** These still read as U: Russian oblique comparatives, French "d'entre les", Italian elision, fullwidth word numerals and leading-connector excerpts.
- **Coverage.** The T2 path is still covered compositionally, not by one end-to-end test.

### not_run

| Item | Reason |
|---|---|
| Full suite and CI | PM-owned |
| Live VLM, GPU and network | out of scope; no paid calls |
| Hypothesis `explore` profile | reviewer's hunt (decision 130) |
| Native-speaker review | not available |
| Attempt-4 mutants A3-A9, x1, x2 | targets unchanged |
| A mutant on the `validate_json_bounded` call | covered by the depth inventory gate |

### Handoff (attempt 5)

- **Current status:**
  - Items 1-4 are done.
  - Lint is clean and the focused and gate runs pass (751).
  - Mutants are killed or equivalent (B5).
  - The docs are updated: `docs/verification.md`, N087, the notes index, `prompts/README.md` and `implementation-notes.md`.
  - Nothing is committed.
- **What was already done:** everything above. Scratch was removed. The kept cited reports are `.tmp/r3-count-reading-a4/mutants*.py` and `mutants*.txt`.
- **What the next agent must do:**
  - The PM commits and refreezes WP9.
  - The PM assigns the delta re-review: F-A4-1 fixed, no regression in the changed lines.
  - The PM answers (l)-(o).
  - The residuals are separate tasks.
- **What must not be repeated:**
  - the runs and mutants above on these bytes;
  - trusting the verifier's own M;
  - reading bare "bỏ" or a non-partitive written "one" in ru de es pt it fr.
