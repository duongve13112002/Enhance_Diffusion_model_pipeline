# R3-GATE-NOFAMILY: marked `no`/`not` syllables and the letter-spacing hole (2026-10-16)

Brief: `.tmp/pm-state/briefs/gate-nofamily.full.md` (main checkout). Pre-mortem: `.tmp/premortem/gate-385.md` (main checkout). Requirements: R-239, R-050, R-261. Decisions 130, 282g, 385, 389. Responsible role: Sonnet implementer (`claude-sonnet-5-5`); reasoning effort not set by the brief, not claimed. High-risk (negation, evasion).

## Step 0 (settled by the PM in the brief; logged, decisions 385/389)

PM decisions:

1. Closed list of real Vietnamese words freed from the `no`/`not` reading: `nô`, `nốt`, `nơ`, `nó`, `nở`, `nổ`, `nợ` (from `nô lệ`, `nốt nhạc`, `cái nơ` and the four named words). Exact NFC spelling, matched per word on the token's own folded form. Not every marked spelling. `nỗ`, `nò`, `nõ`, `nỏ`, `nọ`, `nôt`, `nót` stay refused.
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

Changes (`src/image_correction/generation_keyword_gate.py`): `_NO_FAMILY_WORDS` (closed list), `_no_family_exempt` (exact match on the token's folded form, placed in `_word_cue` after the zero-word check and beside the contraction check), `_SPACED_CUES`/`_SPACED_PREFIXES`, `_single_letter`, `_spaced_letter_cues` (called per view in `denial_cues`; every window of 2+ single-letter tokens, also inside a longer run, joined on the ASCII skeleton, looked up in the zero, never-lifted and liftable English tables; key `None`, never lifted; linear, a window stops when no cue starts with it). Docs once: gate docstring, `docs/generation-pipeline.md` negation bullet, `tasks/R3_VOCAB_WIDEN_TASK.md` row.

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
| `_no_family_exempt` predicate (folded-form membership) | none | N-P3 property, confusable sweep, apostrophe/mark/homoglyph tests | n/a | monkeypatched predicate raising -> `denial_refusal` raises | safety-bound |
| `_SPACED_CUES`, `_SPACED_PREFIXES` | derived from the existing English tables | table-equality test | n/a | window property with an independent cue set; cue never lifted test | safety-bound |
| `_single_letter` (skeleton length 1), window minimum 2 | none | letter-run tests, benign single-letter tests | n/a | monkeypatched scan raising -> refusal path raises; linear-time test | protocol-bound (a cue word has 2+ letters; a run is single-letter tokens) |
| Test literals | none | n/a | n/a | n/a | test-only |

No retained literal is classified `configurable` or `defect`; no hidden default added.

## Handoff

- **Current status:** implementation, tests, docs and checks done in the worktree; nothing committed (PM commits). Scratch under `.tmp/gate-nofamily/` deleted.
- **What was already done:** see Result above.
- **What the next agent must do:** review the delta; COMPOUNDS is the separate next task; decide whether `nỗ` (`nỗ lực`) joins the list and whether Vietnamese cues spelled letter by letter (`k h ô n g`) need the same window scan; Ubuntu CI run is the second-platform evidence.
- **What must not be repeated:** the baseline probes (Greek nu, Cyrillic en, Armenian oh, `nóò` are no `no` cues); do not write refusal tests for them in the denial path.
