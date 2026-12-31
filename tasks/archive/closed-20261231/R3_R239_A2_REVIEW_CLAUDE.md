> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-R239 attempt 2: delta review (QA, Claude Opus 5.5, effort medium)

Scope: `git diff d8c44c3 HEAD` (commit `0b52a10`), reviewed against `tasks/R3_R239_A1_REVIEW_CLAUDE.md` and the a2 section of `tasks/R3_R239_TASK.md`. Decision 112 rule 5 applies: each a1 finding is checked as fixed, and the changed lines are checked for regressions.

## Verdict

**FAIL (one P2).**
- F1, F3, F4, F5 and the combining-mark sibling are fixed as classes.
- F2 is fixed for English and for the Vietnamese one-word heads. The two-word heads (`ví dụ`, `lựa chọn`) still miss one form: a modifier between the head and the number gives a reproduced wrong admission (A2-1). The exact English translation of the same input is refused.
- The fix is a one-line widening of the window used for the pair check.
- A2-2 and A2-3 are P3 and do not block.

## Findings

### A2-1 (P2, low likelihood): a Vietnamese two-word index head followed by a modifier is outside the pair window

- **Where:** `src/image_correction/generation_keyword_gate.py:1134-1135`, read together with `_has_index_head` at `:980-984`.
- **Cause:** `nearby` is `view_words[position-2 : position+3]`. A pair is only seen when **both** of its words lie inside that slice.
- **Class:** index position through a listed head, measured by the head's far word. This is a parity gap inside the F2 class.
  - Vietnamese places the modifier after the noun ("ví dụ mới" = "new example"), so the head's first word sits three words from the number.
  - English places the modifier first ("New Example Two"), so the head sits one word from the number.
  - Docstring rule 2 says "no index word within two words", but `dụ` is within two words.
- **Steps (reproduced; scratch probe through the real TAGS builder and the labelled planner double `_prose`, v3, COMPLETE and TRUSTED):**
  - TAGS `entity:ví dụ mới Hai` → `request`, waived `{hai}`.
  - Same result for `ví dụ lớn Hai`, `ví dụ đầu Hai`, `lựa chọn mới Hai`, `lựa chọn đẹp Hai` and `kết quả tốt Ba`.
  - Prose `"Dùng ví dụ mới Hai."`, ENTITY `ví dụ mới Hai` → `('ví dụ mới hai', 'request', ['hai'])`.
  - Control: `"Use New Example Two."` → `query_unsupported`. `Big Example Two`, `Final Option Two` and `Final Result Three` are also refused.
  - Not affected: `phương án cuối Hai`, `lựa chọn khác Hai` and `kết quả cuối Ba` are refused by other words in the window. One-word heads (`mẫu lớn Hai`) are within two words and are caught.
- **Expected:** refused, like the English translation and like `ví dụ Hai` (`test_a2_f2_a_translated_index_form_refuses_like_the_english_one`).
- **Why it matters:** the roster subject becomes "the ví dụ mới Hai", which is an index into examples. This is the defect a1 F2 was raised for (translation parity), and it still holds for one natural word order.
- **Minimal fix (class level):**
  - Read pairs over a window widened by one word on each side: `_INDEX_HEAD_PAIRS` membership on `view_words[max(0, position - _WINDOW - 1) : position + 2 + _WINDOW]`.
  - Equivalently, flag a pair when either of its words lies within the ±2 window.
  - Add the rows above, plus the prose pair, as refusals.

### A2-2 (P3, docs and residual): plural matching covers only regular English plurals

- **Where:** `_index_head` at `generation_keyword_gate.py:970-977`. The a2 fix table claims "plural and `-ies` forms are matched".
- **Steps (reproduced, TAGS):** each of these is a `request` with the number waived: `Indices Two` (irregular plural of the listed `index`), `Schritte Zwei`, `Beispiele Zwei`, `Voorbeelden Twee`, `Stappen Twee`. Their singular forms are listed and refused.
- **Severity:** plural + cardinal is not a natural index form in any of these languages, and the effect class is R-10 (wrong subject), so this is not blocking.
- **Fix:** either add `indices` and the de/nl/it plural forms, or change the claim to "regular English plurals" and name the rest under R-10.

### A2-3 (P3, residual truthfulness): R-10 is truthful but does not fail closed when the ledger errs, and one listed instance is a measure, not a name

- **Steps (reproduced):** each of these is `request` with the number waived: `Episode Two`, `Season Two`, `Volume Two`, `Tier Two`, `Size Eight`, `Draft of Henry VIII`, and the Vietnamese `cỡ Tám` (size) and `tập Hai` (episode).
- **Concrete wrong admission:** prose `"Shoes in Size Eight."` where the planner double wrongly binds `Size Eight` as an ENTITY gives `('size eight', 'request', ['eight'])`.
  - A size is a quantity binding: rule c refuses it when the ledger tags it as an ATTRIBUTE.
  - The veto does not cross-check that case, so "never a count" in R-10 holds only in the narrow sense.
- **Suggestion:**
  - Add the measure heads (`size`, `cỡ`, `kích`) to `_INDEX_HEADS`, since they have no name reading.
  - Add `tập` and `episode`/`season`/`volume` if the PM prefers over-blocking sequel names.
  - The PM decides R-10 either way. It is recorded truthfully.

## a1 findings: delta check

| a1 item | Fixed as class? | Evidence |
|---|---|---|
| F1 kinship only `ba` | Yes | `_KINSHIP_NOUNS = {"ba"}`. Probes: `hai tôi` is refused; `Ba tôi`, `BA TÔI`, `ba của tôi`, `ba con`, `ba họ` are admitted (R-8). A head before `ba` (`số ba tôi`, `ví dụ ba tôi`, `bước ba tôi`) is refused. The colon is dropped from the kinship closers, as the tracked test checks. The property oracle is now ground truth (`{"ba"}`) |
| F2 index heads | Partly | English singular, regular plurals and `-ies` are fixed. Vietnamese one-word heads and adjacent pairs are fixed. Pairs after a modifier are not (A2-1). Irregular and foreign plurals are not (A2-2) |
| F3 merged spans | Yes | The merged loop uses the same merge as `auto_reference_keywords._query:264-270`. Non-touching merged spans are joined by a space there, so no token crosses a merged span. `normalize_ingress_text` is NFC only (`knowledge_auto_bundles.py:448`), so no compatibility fold can form a token after proof. Probes: `size Ⅺ`, `size ＸＩ`, `X<ZWSP>I`, `X<SHY>I` across attributes all fail closed |
| F4 mutants | Yes | Replayed my a1 M1-M3 on copied allowlist trees (import origin asserted per tree; focused tests number_sense + keyword_gate, `-n 2`, slot limiter): **3/3 killed**. M1 is killed by `test_a2_f4_the_name_head_must_lie_inside_the_entity_span`. M2 is killed by `test_a2_f4_the_word_before_a_kinship_noun_must_be_plain`. M3 is killed by `test_a2_f4_only_entity_relation_and_event_may_overlap_a_waived_number[identity,global]` and by the property |
| F5 docs | Yes | R-8 corrected (`hai em` removed). Rule f and the caller-typed meaning of STRUCTURED are in the `generation_keywords.py` docstring. K1/K2 wording matches the code. A2-2 is a new claim to correct |
| Sibling: marked Roman | Yes | Refused: `Henry VIIÌ`, `Louis XÌ`, `Louis XÍV`, `VÌ SAO`. `Louis X́IV`, `XI<CGJ>V` and `XIV<VS16>` give no keyword at all (fail closed). `Louis Ⅹ Ⅳ` and fullwidth are refused. `Louis Xì` and `Vua Lì` are admitted with no waiver, matching R-11 |

## Residuals R-10 to R-12

- **R-10:** truthful (all listed instances reproduced). It does not fail closed when the ledger errs; the concrete admissions are in A2-3.
- **R-11:** truthful.
  - `Louis Xì` and `Vua Lì` are admitted as words with no waiver. A user is unlikely to spell XI with a grave accent in title case.
  - Over-blocking unaccented heads (`Mau Hai`) is fail-closed.
- **R-12:** truthful. `VÌ SAO` is refused (over-block, fail-closed).

## Checks run

| Check | Command (all through `test_slot.py`, `.venv` Python, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, import origin asserted = worktree `src`) | Result |
|---|---|---|
| Delta tests | `pytest -q -n 2 tests/unit/test_generation_number_sense.py tests/unit/test_generation_keyword_gate.py` | **568 passed** in 8.1 s |
| Property, explore | `--hypothesis-profile=explore --hypothesis-seed=239002 ...::test_no_count_index_or_image_token_is_ever_admitted_property` | 2000 passing, 0 failing, 200 invalid; 6.64% number waived, 2.45% `ba` waived. The strategy draws no head + modifier, so it cannot see A2-1 |
| Probes | Scratch script using the real TAGS builder and the labelled `_prose` planner double (replay of the test doubles, not live) | quoted above |
| Mutants | a1 M1-M3 replayed (3 of the 3-mutant budget) | 3/3 killed |

## Coverage

| Dimension | Result |
|---|---|
| Correctness (changed lines) | A2-1 (P2); the other changed lines are correct on the probes |
| Edge and failure paths | Unicode marks, CGJ, VS16, ZWSP, SHY, fullwidth and compatibility numerals: fail closed |
| Security and secrets | No secret access; no new I/O |
| Evidence binding | Merged-span proof is bound to absolute offsets and the `whole` segment set; correct |
| Configuration audit | New literals are classified safety-bound; no settings. Agree |
| Lifecycle and cleanup | N/A in code. Scratch `.tmp/r3-r239-a2-review/` (probe, mutant trees, basetemps) deleted after the review |
| Tests | New tests pin F1-F4 and the sibling. A2-1 has no row (missing case) |
| Docs | A2-2 claim; R-10 wording (A2-3) |

## not_run

- ruff and mypy: no suspicion (decision 111). The author's output is recorded in the task file.
- Dependent suites (retrieval, references, image_generation): the author ran 1314 tests on these bytes. No repeat (decision 120).
- Further mutants: budget used on M1-M3.
- Live planner or VLM: not allowed by the brief.

## Handoff

- **Current status:** review complete, FAIL on A2-1 (P2). No files besides this one written; nothing staged.
- **What was already done:**
  - Delta tests run.
  - Explore property run.
  - Probes for F1-F3, the marked-Roman sibling and the residuals.
  - a1 mutants replayed (all killed).
- **What the next agent must do:**
  - Fix A2-1: widen the pair window and add the refusal rows.
  - Correct the A2-2 claim or extend the list.
  - The PM decides on the A2-3 measure heads and on R-10.
  - Re-review covers only that delta.
- **What must not be repeated:** the 568-test run and the explore property run on these bytes, and the M1-M3 replay.
