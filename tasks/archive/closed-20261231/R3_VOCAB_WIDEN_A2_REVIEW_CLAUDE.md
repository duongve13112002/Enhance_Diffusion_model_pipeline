> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VOCAB-WIDEN a2: delta re-review (Claude)

- **Reviewer:** fresh Claude Code CLI session, Opus 5.5 (`claude-opus-5-5`), effort high. QA role. This is a delta re-review under decision 112 step 5; I did not write this code.
- **Scope:** `git diff fe1c035 d83d559`, with the worktree HEAD at `d83d559`. Only the delta tests and my own probes were run.
- **Verdict: FAIL.** One P2 finding (A1) is reproduced end to end: the listed finding V2 is fixed only for space- and hyphen-separated forms, not as a class. The other findings are P3 or fail-closed residuals.

## Findings

| ID | Sev | File:line | Bug class and root cause | Exact steps | Observed vs expected | Minimal fix | Status | Sibling sweep |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A1 | P2 | `generation_keyword_gate.py:395-398` (an apostrophe joins letters into one token), used by `_word_reference` :620-628 and `_joined_reference` :631; the parity property is at `test_generation_keyword_gate.py:578-593` | **Identity and binding / tokenization (the V2 class).** `_tokens` keeps an apostrophe inside a word, so `other's` has the skeleton `others`, `VIII's` has `viiis` and `abbildung're` has `abbildungre`. None of these is in the exact-match word lists. The old `skeleton_tokens` splits at the apostrophe (`other`, `s`), so old `subject_is_safe` refuses all of these. The parity property only draws the separators `" "`, `"-"` and `""`, so it never tests an apostrophe. | (1) `probe_pipeline.py`: `rt._keyword_set("entity:the other's dog, entity:lamp")`, and the same for `that's dog`, `the second's hat`, `another's hat`, `Henry VIII's crown` and `the other’s dog` (U+2019). (2) `probe_gate.py` compares the old and new checks. (3) A scratch explore property: the old-denylist words with `'` or `’` plus `s`/`re`/`ll`/`d`. It fails, shrunk to `abbildung're`. | **Observed:** each keyword gets status `request` with `cap=()`, and `generation_subject_refusal(...)` returns `None`. So the roster can read `Image 1 shows the other's dog.` / `... henry viii's crown`. Old `subject_is_safe` returns False and `_old_refuses` returns True for every one of them. **Expected:** `deixis`/`numeral`/`image_reference` → `query_unsupported`, as V2 states ("every refusal of the old `subject_is_safe` is refused by the new gate"). | Add an apostrophe-split view: run `_word_reference` and `_joined_reference` on the tokens split at apostrophes as well as on the joined tokens. The gate already does this for invisible characters with `ignorable_splits`. Apply the same split in `denial_cue_spans` (see the sibling sweep). Add `"'"` and `"’"` (with `s`/`re`/`ll`/`d` endings) to the parity property's separators and endings. | reproduced | **Refused today:** image nouns whose apostrophe-`s` form happens to be a listed plural (`image's`, `photo's`, `fig's`, `picture're` through the glued check), `it's`, `none's`, `zero's`. **Admitted:** deixis (`that's`, `other's`, `another's`, `top's`, `left's`, `this'll`, `they're`, `those're`, `last's`), number words (`two's`, `second's`), Roman numerals (`VIII's`), image nouns without a listed plural (`abbildung're`). **The same root cause on the denial side** (a1 code; P3 on its own, but the same fix covers it): `no'dog`, `without's`, `never'd`, `nothing's`, `nobody's` and `ko's` are not denials. |
| A2 | P3 | `generation_keyword_gate.py:434-462` (`skeleton_text` joins only runs of single letters) | **Unicode / split spelling (the V1 class), adversarial.** | `rt._keyword_set("entity:party table, negative:dog", enhanced_tags="entity:do g, entity:balloons")` | **Observed:** the caller query `do g` is requested. **Expected:** excluded. `d o g`, `d-o-g` and `d.o.g` are excluded. | Optional: compare against the whitespace-free skeleton of the caller as well (`"".join(words)`), on top of the per-word check. | reproduced | `d o g`, `d.o.g`, `dog’s bowl`, accents, ß, æ, þ, ø, ł and đ, in both directions: all excluded. Script-g (`doɡ`) and Cyrillic (`dо g`) drop the whole caller ledger (fail closed). Only a mixed split such as `do g` gets through. A query like this is unlikely to retrieve the object, and it needs the caller's planner to emit a broken spelling. |
| A3 | P3 | `test_generation_keyword_gate.py` (no row pins `第` without a numeric neighbour) | **Test gap.** | Reviewer mutant m2 deletes the `_CJK_ORDINAL` check (`generation_keyword_gate.py:615-616`). Focused tests: `-k "numbering or parity"`. | **Survived** (27 passed): `第二只狗` is still refused through `numeric('二')`. The `ci` parity property did not draw `第` on its own. | Add a row such as `("第几只狗", NUMERAL, BOTH)`. | reproduced | m1 (the caller side compared on the `_fold` view only) is killed: 2 failed. |

## Recorded over-block costs (point 3 of the brief)

All of these fail closed: the keyword is dropped or the prompt is capped at `query_unsupported`, `negation_scope_unproven` or `dropped_subject_unresolved`, and generation goes text-only with the reason recorded. None of them is a false pass, so none blocks. Each one costs automation, which the user also targets, so I record them as **P3 residuals** for a PM or user decision.

| Residual | Class | Judgement |
| --- | --- | --- |
| R1: capped prompts go from 29 to 41 of 60 (e2e count phrases `each`, `top`, `other`, `following`, `figs`) | Reference-safety denylist on common words | Fail-closed. Old `subject_is_safe` refuses the same words, so this is the parity V2 required. Relaxing it (for example, position words only near an image or weak noun) changes product semantics and needs the user. |
| R2: `Henry VIII`, `size XL`, `Li`, `Formula One`, `first aid`, `top hat`, `one dog` | Number words, Roman numerals and deixis as whole tokens | Fail-closed. Probes confirm `top hat` → `deixis` and `Formula One` → `numeral`. Old refuses both. |
| R3: Vietnamese `ba`, `năm`, `hai`, `thứ`, `sau`, `phải`; `cạnh tranh` | Vietnamese number, deixis and image words matched exactly | Fail-closed. This costs real Vietnamese prompts ("năm" is also "year", "ba" is also "father"). The user named Vietnamese, so this should be a tracked follow-up, not a blocker. |
| R4: `上海` and other CJK position characters anywhere in a run | Substring match with no CJK word segmentation | Fail-closed. The probe gives `上海` → `deixis`. `han` is not in the committed profiles' `keyword_scripts` (`[latin]`), so the default deployment does not see this yet. |
| R5: 126 Latin letters without an ASCII fold (`ħ`, `ŋ`, `ĸ`, ...) refuse as `negation_cue` and also taint their clause segment | Unprovable cue absence | Fail-closed, and the conservative reading of F3. A Maltese or Sami proper name caps its prompt. Acceptable until a reviewed fold table exists. |
| R6: `drop`/`drops`/`skip` as cues (`water drops`, `drop earrings`) | Removal verbs as whole-token cues | Fail-closed. Recorded in the gate comment. |

## Coverage

| Item | Result |
| --- | --- |
| V1: the same folding on both sides | **Fixed as a class** for marks and look-alikes. `_negated_texts` and `_overlaps_negated` both use `_views` (fold plus `skeleton_text`), so every a1 comparison is still made and the change can only exclude more. Pairs tested in both directions: ß/ss, crème brûlée, đèn/den, mèo, bánh mì, Þórr/thorr, æble, smørrebrød, łódź, naïve, piñatas→pinata, NFD tilde, `đog`, `døg`, `d o g`, `d.o.g`. Prose ledgers (`no crème brûlée`, `không có mèo`) exclude the caller form too. My explore property (random marks on random letters, NFC/NFD, case and four shapes, 2000 examples) passed. Residual: A2. |
| V2: parity with the old `subject_is_safe` | **Incomplete:** A1 (apostrophe forms). `auto_reference_safety.py` is byte-identical (`git diff --quiet` against both `fe1c035` and `7be1b36`), as are `auto_reference_negation`, `auto_reference_keywords` and `reviewed_ledger`. The ported lists are supersets of the old families: deixis, weak window, Roman (2..89 ⊇ 2..39), Vietnamese window `đầu`, and CJK deixis now standalone. |
| V3: added cues | Present and tested (`test_the_a2_removal_and_slang_cues_are_denials`). The exclusions are recorded in the comment. The same apostrophe gap applies (`ko's`), covered by A1's fix. |
| F3: unfoldable Latin | Fixed. The probe gives `ŋo dog` and `ħ` → `negation_cue`. Folds æ/œ/ð/þ stay admissible. |
| F5: MR2 and MR3 | The tracked tests are present and pass in the delta suite. I did not replay the author's MR2/MR3; their killed results are trusted (decision 110). My reviewer mutants: m1 killed, m2 survived (A3). |
| F6: per-test `max_examples` | Removed from both a1 properties. The remaining overrides in `test_generation_retrieval.py` and `test_generation_references.py` already exist at `7be1b36` (3 + 3), outside a1's F6 list. Note: the `ci` profile now runs 100 examples where it ran 500/400 before; `explore` widens them. |
| Regression: negated or counted entity to keyword | None found in the delta. The a2 F1 forms and the a1 attack table pass (delta suite 477 passed). The overlap change is a strict superset. |
| Refusals stay fail-closed, no crash | Every probe returns a status or refusal code. `skeleton_text` raises TypeError only on a non-string, and both call sites pass strings. No exception came from any probe input (CJK, Cyrillic, NFD, script-g, apostrophes). |
| Configuration audit | No setting, schema or profile changed (`config.py` and `configs` are byte-identical to a1). New literals are safety-bound lists, `_WINDOW = 2` and `_LATIN_FOLDS`: classified and acceptable. |
| Lifecycle, secrets, platform | Nothing is started and no secret path is touched. Pure functions, platform-neutral. |
| Docs | Due at acceptance. The module docstring's "a superset of the `auto_reference_safety` denylists" is false until A1 is fixed. |

## Commands

All commands ran on a copied tree (`src`, `tests`, `configs`, `contracts`, `prompts`, `pyproject.toml`) under `.tmp/r3-vocab-widen-a2-review/`, through `.tmp/pm-scripts/test_slot.py`. Environment: `.venv` Python 3.12.10, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `-X faulthandler`, `-p no:cacheprovider`, basetemp, `TEMP` and `TMP` under the scratch directory, `ANTHROPIC_*` unset. Import origin asserted: the copied `src/image_correction/__init__.py`.

- **Delta tests:** `pytest -n 2 test_generation_keyword_gate.py test_generation_retrieval_attacks.py test_generation_retrieval.py test_generation_references.py` → **477 passed**.
- **Explore:** `pytest -n 2 --hypothesis-profile=explore -k property` on the gate and attack files plus my scratch file → the 5 changed properties and my marked-spelling property passed; my apostrophe parity property **failed** (A1).
- **Probes:** `probe_gate.py` (old vs. new per string) and `probe_pipeline.py` (end-to-end `_keyword_set` and `_prose` doubles). The pipeline probe, delta-suite and explore output is kept in `.tmp/r3-vocab-widen-a2-review/driver.log`. The `probe_gate.py` output is quoted in A1's sibling sweep. The scripts and copied trees (62 MB) were deleted at cleanup.
- **Mutants:** m1 and m2 on separate copied trees, focused tests, `-n 2 -x`.

## not_run

- **ruff and mypy:** no concrete suspicion (decision 111).
- **Full suite and CI:** worktrees never run them.
- **The 8 other delta files of the implementer's 12-file suite** (config, hash scopes, `auto_reference_*`): their inputs are byte-identical to a1 for this delta.
- **Replays of the author's MA1-MA8 and MR2/MR3:** sampled only through my m1 and m2.
- **Coverage replay on the 60 R3-E2E prompts:** it uses the implementer's double. The 41/29 numbers are taken from the task file.
- **GPU, live planner and knowledge service:** out of scope.
