> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 CI fix C10: stale tests and the blank-symbol admission regression

Branch `r3-ci-fix-c10` at `a9d9124f` (worktree `.tmp/worktrees/r3-lang-model`). Requirements: R-261 (zero reference text leaks, unverifiable never passes).

## Goal

Make the C10 and remainder CI nodes that the read-only trace classified pass for the right reason:

- 11 test-bug items: stale tests whose behaviour was changed on purpose.
- 1 product regression: `free_text_is_safe` admits U+2800, even a text made only of U+2800.

Source of the classification: `.tmp/ci-triage/R3_CI_TRACE_C10_TASK.md` (final table, HEAD 54fb75ef). Read it first. It is read-only for you.

## Scope

| Item | Fix owner | Note |
|---|---|---|
| C10 fix282_count_reading (18), fix282_multi_kind (3), fix282_chunking (1) | test | `cbebd5be`, decisions 630/631 |
| C10 generation_enhancement (22) | test | shared fixture `tests/unit/test_prompt_enhancement_modes.py:84-108`; re-count C09 nodes that use it |
| knowledge_runtime (1), ci_test_shard (1) | test | ceilings removed by decisions 315/628: the test must assert no source ceiling, not a refusal at 101/65 |
| placement_language_tags (1) | test | refusal still happens; only the wording changed |
| retrieval_eval_store (3) | test | decision 631 exact NFC |
| claude_usd_all_calls (2), audit_a1_intent (1), concept_selection_prompts (1) | test, after you confirm on HEAD | triage reading only |
| auto_reference_safety (2) | product | restore the blank-looking-character refusal; see below |

Out of scope:

- `retrieval_eval_metrics`: awaits a user decision. Do not touch it.
- The unclassified items (vast_job_sets, wp8_evaluation, knowledge_concept_labels_cli, b3_tls_qualifier, fold_order_check, vast_host_runtime): they wait for the fresh CI run 45018633010.
- C09 planner payload builder, C11 pins, C12 ratchets.

## Product regression (WITHDRAWN by the PM, 2026-11-22)

**Correction:** the restore below was a PM error and is withdrawn. `eba0ce82` Step 10 (`tasks/R3_AUDIT_FIX_A1_TASK.md:326-331`, "remove the remaining assignment/glyph veto") removed the glyph and default-ignorable veto on purpose, under decisions 628-630 and 589. The product source is back at HEAD (`git diff a9d9124f -- src` is empty); `test_auto_reference_safety.py` and the 7 `test_generation_keyword_gate.py` nodes are stale or already agree with HEAD. The text below is the withdrawn plan, kept as history.

- **What happened:** `eba0ce82` (audit fix A1, decisions 628-633) dropped `_BLANK_SYMBOLS` from the gate. `has_invisible` (`generation_keyword_gate.py:43-57`) refuses only categories Cc, Cf and Cs. U+2800 is So. No decision authorizes the change, and `test_auto_reference_safety.py:94-99` still expects the case to be refused.
- **PM decision (conservative, fail-closed, restores prior behaviour):** restore the refusal.
- **Constraints on the fix:**
  - It is a character-level safety invariant (CLAUDE.md section 5 allowed literal, class `safety-bound`). It is never a human-language word list and never a per-language rule (decisions 589, 629).
  - One shared definition. `knowledge_auto_bundles.py:167` already holds a duplicate set (`⠀ ㅤ ﾠ`).
  - Cover the 8 sibling call sites the trace lists.

## Pre-mortem (Gemini c10-premortem-1, PM-read)

Full catalogue: `.tmp/pm-state/archive/c10-premortem-1-gemini.md`. Read it. Your attempt-1 tests come from its classes 1.1-5.3 and 7.1-7.5.

**What existed before `eba0ce82`:** the code below. It is the PM's binding target.

```
if category in {"Cc", "Cf", "Co", "Cs", "Cn"} and not character.isspace(): refuse
if is_default_ignorable(character) or character in _BLANK_SYMBOLS: refuse
_BLANK_SYMBOLS = {BRAILLE PATTERN BLANK, HANGUL FILLER, HALFWIDTH HANGUL FILLER,
                  HANGUL CHOSEONG FILLER, HANGUL JUNGSEONG FILLER}
```

**Notes on that code:**
- `is_default_ignorable` still exists in `knowledge_unicode.py:677`. It works from the pinned `DEFAULT_IGNORABLE_RANGES` table, so the result does not change with the Python Unicode version.
- That table already covers CGJ U+034F, the variation selectors, the tag characters and the four Hangul fillers. U+2800 is the only blank symbol it does not cover.

**PM guidance:**
- **Restore exactly that prior behaviour** (Co and Cn included) as one shared definition. Use it in `has_invisible` and in the duplicate at `knowledge_auto_bundles.py:167/1533`.
- **Anything beyond it** (refusing unanchored combining marks, for example `"̀hat"`) is a new refusal. List it in Step 0 with the false-refusal cases (Vietnamese, Thai, Devanagari, Korean syllables), but do not implement it.
- **`subject_is_safe`** admits the Hangul fillers today, because they are category `Lo`. Include it among the call sites.
- **Emoji:** VS16 and ZWJ are default-ignorable or `Cf`, so an emoji like ❤️ is refused in free text. That was the prior behaviour. State the measured effect on the test fixtures.

## Step 0

Status: Step 0 written, STOP for the PM. No source or test file is edited yet. The Gemini pre-mortem catalogue was not in this file when Step 0 was written (it is added to the plan once it lands).

### 0.1 Measured on HEAD a9d9124f

One pytest run (`.tmp/c10fix/run_head.sh`: 14 files, `-n 2`, slot limiter): **45 failed, 618 passed, 1 skipped in 38.93 s**. A second `--tb=line` pass (`run_cause.sh`) read the causes of the distinct failures. Import origin of the probe checked: worktree `src` (a first probe with `-I` read the root checkout and was discarded).

| Item (scope table) | Failing on HEAD | Cause (measured) | Intended behaviour, citation | Planned test change |
|---|---|---|---|---|
| fix282_count_reading (CI 18) | **19** | 12 params of `test_an_unsupported_reading_is_count_unestablished` (`:186-200`, `reading_supported` is `True`), plus 7 other nodes (`:305`, `:322` x3, `:358`, `:397`, `:438`; the cause is a symptom only: binder returns a group where the test expects refusal, `DID NOT RAISE AutomaticPlacementError`) | `cbebd5be`, decisions 630/631: the reading is checked by structure and exact NFC quote only | the 12 digit/numeral-word cases: see open question Q1. The other 7: **not yet read against the source** (`unmeasured`) |
| fix282_multi_kind (3) | 3 (`:168`, `:293`, `:320`) | same retired F1/F2 reading rules | same | as above (Q1) |
| fix282_chunking (1) | 1 (`:195`) | value 999 + span "1000 cups" is now `COUNT_INCONSISTENT`; `count_above_bound` (`observation_audit.py:2597`) still bounds a model value above `COUNT_VALUE_MAX` | parser bound kept (protocol-bound) | feed a model value above `COUNT_VALUE_MAX`, assert `REPLY_BOUNDS`; add the 999/1-box case asserting `COUNT_INCONSISTENT` (nothing removed) |
| generation_enhancement (22) | **0** (`test_prompt_enhancement_modes.py` passes on HEAD) | not reproduced on a9d9124f | n/a | no change; CI nodes of C10 may be in other files (`unmeasured`) |
| claude_usd_all_calls (2), audit_a1_intent (1), concept_selection_prompts (1) | **0** | all pass on HEAD | n/a | no change |
| knowledge_runtime (1) | 1 (`api-public_page_size-101`) | `config.py:6531` `Field(ge=1)` only; test comment `:189` already states "no source ceiling (decision 315)" | no ceiling, decisions 315/628, `cd343b60` | move case 101 out of the refusal list into the accepted case (101 and a large value accepted); keep every refusal case (0, negative, sequential values) |
| ci_test_shard (1) | 1 (`1-65`) | `MAX_SHARDS` removed by `9e16a22d`; `scripts/ci_test_shard.py:48-51` checks `total >= 1` | same | move `65` to an accepted case; keep `0`, negative, index >= total refusals |
| placement_language_tags (1) | 1 (`:71`) | refusal still raises; message is `placement semantic guard must declare supported_languages`, test matches `"explicitly"` | `cbebd5be` | change only the `match=` text; the `ValidationError` assertion stays |
| retrieval_eval_store (3) | 3 (2 `test_base_validation_refuses[same folded keyword]` `:207`; `test_queries_round_trip_and_duplicate_groups` `:287`: `[] != [['q1','q2']]`) | `trigram_fold` is exact NFC (`concept_mentions.py:50-52`); decision 631 | the store treats only NFC-identical keywords as the same | the fixtures need keywords that fold the same under exact NFC (e.g. NFD vs NFC form); no refusal removed. Q2 |
| claude_client (1) | 1 (`:840`) | not in the scope table; trace: `34faa508` repairable `binding_target_kind` | n/a | **not in scope: Q3** |
| enhancer_image_references (14) | 14 (3 + 10 `:195` TypeError `unsafe_texts` vs `unsafe_field_ids` + 1 property) | not in the scope table; `cbebd5be` / `737670bd` | n/a | **not in scope: Q3** |
| auto_reference_safety (CI 2) | **1** (`red⠀hat`, `:96`) | product regression, section 0.2 | `test_auto_reference_safety.py:94-99` | none (the test is right) |
| retrieval_eval_metrics | untouched | awaits the user | | |

### 0.2 Product fix: blank/invisible characters

**Prior behaviour (measured, `git show 8302df56^`):** `_control_refusal` refused non-space `Cc/Cf/Co/Cs/Cn`, every Default_Ignorable code point (`is_default_ignorable`, `knowledge_unicode.py:677`) and `_BLANK_SYMBOLS` (U+2800 and four Hangul fillers). HEAD keeps only `Cc/Cf/Cs` (`generation_keyword_gate.py:52-57`).

**Invariant (fail-closed refusal set, safety-bound):** a character is refused when it is (a) a non-space `Cc`, `Cf` or `Cs` (as today), or (b) Default_Ignorable_Code_Point (the existing committed table `DEFAULT_IGNORABLE_RANGES`, Unicode 15.0.0 = Python 3.12 `unicodedata`; it already holds U+115F, U+1160, U+3164, U+FFA0, U+17B4/5, U+034F, U+FE00-FE0F, tags), or (c) in `BLANK_SYMBOLS`. A text is safe only when it has a non-whitespace character and no refused one. `unicodedata` cannot express (b) or U+2800 as a property, hence the table and the one explicit set.

**Remaining explicit code points** (`BLANK_SYMBOLS`, renders as blank, not whitespace, no Unicode blank property): U+2800 braille blank (category `So`, the only one not in (b)), U+3164 and U+FFA0 (already in (b); kept in the set because `knowledge_auto_bundles` folds them to a space, see below). No word, no language.

**One shared definition:** new leaf module `src/image_correction/hidden_characters.py` (imports `knowledge_unicode.is_default_ignorable` only; `knowledge_unicode.py` is generated, not edited) with `BLANK_SYMBOLS` and `is_hidden_character(char)`. `generation_keyword_gate._control_refusal` calls it (`has_invisible`, `free_text_is_safe`, `transfer_text_is_safe`, `subject_is_safe`, `generation_subject_*`, `surface_refusal`, `keyword_refusal` all follow). `knowledge_auto_bundles.py:167` imports `BLANK_SYMBOLS` instead of its own set (its normaliser still folds them to a space, which is its contract, `:1533`).

**Measured on HEAD, probe `.tmp/c10fix/probe_sweep.py` (admitted = True means the gate lets it through; `only` = text of that character alone, tested also as `red<c>hat`):**

| Char | `free_text_is_safe` | `subject_is_safe` | `transfer_text_is_safe` | `generation_subject_is_safe` | `has_invisible`/`surface_refusal`/`keyword_refusal` | `normalize_rewrite_text` |
|---|---|---|---|---|---|---|
| U+2800 | admitted | refused (not a letter) | admitted | admitted | not refused | refused |
| U+3164, U+FFA0, U+115F, U+1160 | admitted | **admitted** | admitted | admitted | not refused | refused |
| U+17B4, U+034F, U+FE0F (Mn, hidden) | admitted | **admitted** | admitted | admitted | not refused | refused |
| U+E0020, U+200B (Cf) | refused | refused | refused | refused | refused | refused |
| U+E000 (Co), U+0378 (Cn) | admitted | refused | refused | admitted | not refused | Co refused, Cn admitted |

**The 8 sibling sites (file:line, all reach `_control_refusal`; refuse the class today: none):** `auto_reference_synthesis.py:1182` (`free_text_is_safe`), `knowledge_auto_bundles.py:1190` (`transfer_text_is_safe`), `model_text_contract.py:454,462` (`transfer_text_is_safe`), `model_text_reader.py:218-230` (`transfer_text_is_safe`), `generation_references.py:1075`, `generation_request_images.py:105`, `generation_untrusted_keywords.py:165,206` (`surface_refusal`, `generation_subject_is_safe`), `generation_keywords.py:152` (`keyword_refusal`). Fixed by the one change; each is covered by a test that calls the site's real entry function with a tiny fixture where one exists, else by the shared-function test plus a test that the site imports the shared gate (stated as such in the report).

**Other gates that decide blank/invisible/safe (not routed through the gate):** `editor_contracts.py:81-131` `normalize_rewrite_text` refuses the class (its own Unicode 16 table, 14 ranges); `route_a_credential_shape.py:62-71` strips it before a credential shape test (own set, `Cn/Co/Mn/Mc/Me` too); `knowledge_auto_bundles.py:1533` folds to space (`_normalize_once` measured: U+2800/3164/FFA0 -> space, U+17B4/FE0F dropped); `prompt_segments.py:137-139`, `route_a_context.py:130-150`, `text_carriers.py:158-162`, `text_check.py:107,341`, `placement_verification.py:214` use `isspace`/`Cf` on prompt text for boundaries and comparisons (`unmeasured`: not admission gates; a U+2800-only prompt segment is the thing to probe); `openai_transport_safety.py:31`, `reference_retrieval.py:1092`, `qwen_service.py:146` are token/identifier shape checks (`isspace`/`isprintable`), not prompt or subject text. The duplicate tables (editor_contracts, route_a_credential_shape) are listed, not merged (outside the brief).

**Tests:** parametrised per gate for U+2800, U+3164, U+FFA0 (and U+115F, U+1160, U+17B4, U+034F, U+FE0F): alone and inside a word refused; letters, digits, punctuation, ordinary and no-break spaces inside a word still admitted. Hypothesis property: for texts over an alphabet from the class, `free_text_is_safe` is False; over letters/digits/spaces it is True; plus an exhaustive sweep over all code points that `is_hidden_character` equals the definition (category rule, `is_default_ignorable`, `BLANK_SYMBOLS`). Mutants (3-10) on the changed lines run on a scratch copy.

**Literal-table impact:** `tests/support/literal_table_inventory.json` has 97 rows over 41 files (`grep` of the keys; 28 in `config.py`). None is for `generation_keyword_gate.py`, `auto_reference_safety.py`, `knowledge_auto_bundles.py`, the new module or any test file I plan to edit; `config.py` is not edited. The scanner reads decision-id and provider-name keyed tables only; `BLANK_SYMBOLS` has neither. Expected: 0 new rows, 0 stale. Verified at the end by `test_src_no_literal_tables.py`.

### 0.3 Class sweep for the test items (partial)

Done: the three ceiling files above (`test_knowledge_runtime.py:189,215,230`, `test_ci_test_shard.py`, `test_placement_language_tags.py:71`). Not done (`unmeasured`, planned grep over `tests/unit` for `pytest.raises` next to a boundary value, `MAX_`, `_65`/`101` shapes and `match="explicitly"`): every other test asserting a ceiling or word list removed by 315/628/630/631; found ones are listed in the report, not fixed.

### 0.4 Questions for the PM (ranked)

1. **Q1 (blocks 19+3 nodes).** The 12 + 1 failing "unsupported reading" cases assert that a reading (a digit or a number word next to the quote, a numeral outside the quote) is `COUNT_UNESTABLISHED`. Decisions 630/631 retired those rules, so I would delete them or turn them into "accepted by the structural check". That deletes refusal assertions. Do you allow it, case by case, each with the introducing commit? The other 7 nodes (`:305`, `:322` x3, `:358`, `:397`, `:438`, multi_kind `:168`, `:320`) assert refusals the binder no longer makes. I will read the source and report each as stale or as a lost safety refusal before editing; I will not weaken them without your word.
2. **Q2.** `retrieval_eval_store`: keep the exact-NFC reading (fixtures change) as the scope table says, given `retrieval_eval_metrics` stays open?
3. **Q3.** `enhancer_image_references` (14) and `claude_client` (1) fail on HEAD, are in the trace, are not in the scope table. Add them (same causes)?
4. **Q4 resolved by the PM pre-mortem section (lines 41-62):** restore exactly the prior set, Co and Cn included: non-space `Cc/Cf/Co/Cs/Cn`, `is_default_ignorable`, and the blank symbols (U+2800 and the four Hangul fillers; the fillers are in the Default_Ignorable table, so the shared set holds U+2800 plus the fillers by name for the bundle fold). Section 0.2 above said "Cc/Cf/Cs" for (a); read it as `Cc/Cf/Co/Cs/Cn`. Beyond-prior refusals (an unanchored combining mark such as `"̀hat"`) are not implemented; the false-refusal cases (Vietnamese tone marks, Thai, Devanagari, Korean syllables) go into the report list. `subject_is_safe` is among the sites (measured: it admits U+3164/FFA0/115F/1160/17B4/034F/FE0F, category Lo/Mn).
5. **Q5.** The Gemini catalogue named in line 43 lives under `.tmp/pm-state/`, which my limits forbid me to touch, so I did not read it. Copy it into `.tmp/c10fix/` (or tell me reading is allowed) before the go; the class tests 1.1-5.3 and 7.1-7.5 come from it.
6. **Q6.** `knowledge_auto_bundles._normalize_once` (`:1533`) maps U+2800/3164/FFA0 to a space and drops other default-ignorables; it is a key normaliser, not a refusal. I will share only the symbol set (so both agree on what is blank) and keep the fold. If you want it to refuse (as `_REFUSED_CATEGORIES` already does for Cs/Co/Cn), say so: it changes the knowledge keyword contract.

Emoji and fixtures (the PM's request): 47 lines match an emoji, ZWJ or variation-selector pattern in 30 test files (`Grep` count, `tests/**/*.py`). Which of them reach the gate is `unmeasured`; I measure it by running the sibling tests of the changed modules after the change and listing every failure caused by the new refusal (never silently editing a fixture).

## Progress (after the PM go; PM answers Q1-Q6 applied)

Done, uncommitted, measured (`.tmp/c10fix/*.log`):
- Product fix: new `src/image_correction/hidden_characters.py` (`is_hidden_character`, `has_hidden_character`, `BLANK_SYMBOLS`, `SPACE_LOOKALIKES`); `generation_keyword_gate._control_refusal` calls it (prior set restored: non-space Cc/Cf/Co/Cs/Cn, `is_default_ignorable`, blank symbols); `knowledge_auto_bundles` imports `SPACE_LOOKALIKES` (fold unchanged). `tests/fixtures/language_table_registry.json`: row `knowledge_auto_bundles::_BLANK_SYMBOLS` -> `hidden_characters::_HIDDEN_CATEGORIES`. New `tests/unit/test_hidden_characters.py` (class tests 1.1-5.3, 7.1-7.5, exhaustive code-point sweep, Hypothesis). Sibling run: 858 passed, 7 failed (P0 below).
- Test conversions passing: knowledge_runtime (page size), ci_test_shard (65), placement_language_tags (wording), retrieval_eval_store (3), fix282_chunking (1 + 2 new), fix282_count_reading (5 consistent cases converted + binder/relation/property/automatic), fix282_multi_kind (2). Run t2: 8 failed, 178 passed (the 8 are P1/P2).
- Pass on HEAD already, no change: generation_enhancement, claude_usd_all_calls, audit_a1_intent, concept_selection_prompts.

Product findings, NOT edited (a decision-630 retirement cannot be told from a lost refusal; PM criterion):
- P0 (conflict, needs PM): `tests/unit/test_generation_keyword_gate.py:106-120` (`test_model_subject_is_not_vetoed_by_assignment_or_glyph_shape` for U+E000, U+F0000, U+0378, U+2800, U+3164, U+FE0F; `test_any_noncontrol_scalar_can_belong_to_a_model_subject`, Hypothesis found U+D7A4, Cn) assert the OPPOSITE of the restored refusal (7 nodes fail). Emoji effect: the only failures in the 13 sibling files (858 passed) are these 7. The same commit family wrote this test and `test_auto_reference_safety.py:94-99`; the PM picks.
- P1: 7 rows of `test_an_unsupported_reading_is_count_unestablished` (thêm 3 cái cốc delta 2 / `3 cái cốc`; أضف ٣ delta 4; 桌上要有三个杯子 total 2; `2 or 3 mugs`; `add 12 mugs` value 2 quote `2 mugs`; 再加十一个杯子 value 1 quote `一个杯子`; أضف ١٣ value 3 quote `٣ أكواب`): the model value contradicts the numeral in its own exact quote, or the quote is ambiguous or starts inside a numeral token. `reading_supported` (`add_counts.py:32-47`) accepts it; `validate_placement` (`observation_audit.py:2602-2638`) only compares the box count with the model's own value; `automatic_placement.py:521,559` sets `expected_count = len(new_boxes)`. Whether a later verifier refuses it: not shown. Rows left as written (failing).
- P2: `test_fix282_multi_kind.py::test_cross_kind_refusal_refuses_every_kind[bowl1-placement_target_ambiguous]`: two kinds citing the same count phrase ("add 2 cups") are both accepted; `_cross_kind_refusal` (`observation_audit.py:2715-2737`) checks slots, indices and boxes only (the span check went with `8302df56`); one count applied to two kinds. Left failing.

Later in the same pass (run t4: 8 failed, 249 passed; the 8 are P1/P2): `test_enhancer_image_references.py` converted (3 rows moved to a `candidate_contains_image_index` test citing `cbebd5be`, property test now accepts the two refusal codes, `unsafe_texts` -> path-based `_reader_with_unsafe_candidate` per `737670bd`); `test_claude_client.py:840` now expects the kept reply (`34faa508`) and the stale comment in `claude_client.py:984` is corrected.

## Final state after the PM correction (restore withdrawn)

- Product source: reverted to HEAD, `git diff a9d9124f -- src` = 0 lines. The "Product fix" bullet above is superseded. Two untracked files remain that the PM must `rm` (tool_guard blocked my deletion): `src/image_correction/hidden_characters.py`, `tests/unit/test_hidden_characters.py`.
- P0: resolved as stale-by-design. `test_auto_reference_safety.py` now expects U+2800, U+3164, U+FFA0 to be admitted (`eba0ce82` Step 10); the 7 `test_generation_keyword_gate.py` nodes pass on HEAD again.
- P1 (7 rows): converted to `test_a_value_that_differs_from_the_numeral_in_its_quote_is_the_models_reading` (`cbebd5be` retired the numeral rules; decision 630; accepted risk, no rule-based numeral parse).
- P2: `cbebd5be` removed `spans_overlap` from `_cross_kind_refusal`; `tasks/R3_AUDIT_FIX_A2_TASK.md:180` says "numeral parsers and overlapping-phrase heuristic removed". Converted to `test_two_kinds_citing_one_count_phrase_are_no_longer_refused_for_the_span`; the BOXES_OVERLAP refusal row stays.
- Finding only: the comment at `claude_client.py:~984` is stale (the code also passes binding codes through `REPAIRABLE_SCHEMA_CODES`); not edited.
- Verification: 12 test files (changed + siblings) 656 passed, 1 skipped, exit 0; gates run: `test_src_no_literal_tables.py` and `test_knowledge_auto_bundles.py` pass; `test_language_table_ratchet.py` 2 failed on HEAD-wide drift (e.g. `config.py::STANDALONE_OPTIONAL_SECTIONS 10 > 7`), none of my files. ruff check, ruff format --check, flake8 clean on the changed test files after formatting `test_retrieval_eval_store.py`. Mutants: `not_run`, only tests and a revert changed, no product lines.

Earlier STOP note (superseded): STOPPED at the step budget (about 98 tool calls after the go; the brief said stop past 90). NOT done, `not_run`: mutants (3-10) on the changed lines; `ruff check`, `ruff format --check`, flake8 on the changed files; rerun of `test_src_no_literal_tables.py` and `test_language_table_ratchet.py` after the last edits (the ratchet fails on HEAD-wide drift unrelated to this task: 1316 unregistered and 31 stale rows by `.tmp/c10fix/ratchet_diff.py`, `config.py::STANDALONE_OPTIONAL_SECTIONS 10 > 7`; only my own row, `knowledge_auto_bundles::_BLANK_SYMBOLS` stale -> replaced, is handled); the test class sweep grep for other ceiling or word-list assertions; moving the HELD comment in `test_fix282_count_reading.py` so it sits above all 7 held rows (today it sits above only `2 or 3 mugs`); scratch removal (`.tmp/c10fix/` still holds logs, probes, the pre-mortem copy).

## AUTO PROGRESS 2026-11-22T19:08:04+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-lang-model):
  - `## r3-ci-fix-c10`
  - `M src/image_correction/knowledge_auto_bundles.py`
  - `M tests/unit/test_auto_reference_safety.py`
  - `M tests/unit/test_ci_test_shard.py`
  - `M tests/unit/test_claude_client.py`
  - `M tests/unit/test_enhancer_image_references.py`
  - `M tests/unit/test_fix282_chunking.py`
  - `M tests/unit/test_fix282_count_reading.py`
  - `M tests/unit/test_fix282_multi_kind.py`
  - `M tests/unit/test_knowledge_runtime.py`
  - `M tests/unit/test_placement_language_tags.py`
  - `M tests/unit/test_retrieval_eval_store.py`
  - `?? src/image_correction/hidden_characters.py`
  - `?? tasks/R3_CI_FIX_C10_TASK.md`
  - `?? tests/unit/test_hidden_characters.py`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tests/unit/test_fix282_multi_kind.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tests/unit/test_fix282_count_reading.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tests/unit/test_auto_reference_safety.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tests/fixtures/language_table_registry.json`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/src/image_correction/claude_client.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/src/image_correction/knowledge_auto_bundles.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/src/image_correction/generation_keyword_gate.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tasks/R3_CI_FIX_C10_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tests/unit/test_claude_client.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tests/unit/test_enhancer_image_references.py`
- last assistant text: Status: converting P1 is done. I'm now tracing P2, to find which commit removed the same-count-phrase check from '_cross_kind_refusal' and whether a task file calls it deliberate.
