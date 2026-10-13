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
- Ambiguity costs, all demotions: "dos" in Portuguese text reads as Spanish 2; Vietnamese needs diacritics; Korean "열" is ambiguous and Sino-Korean and on'yomi numerals are unread; Thai word-internal matches are possible; Russian genitive/oblique forms ("не менее трех кружек") read nothing; trailing relative markers ("dua cangkir lagi", "еще две кружки", "dos tazas más", "deux tasses de plus") read nothing; ja/ko/th relative forms read nothing.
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
