> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-QUANTITY-CAPS attempt 2, delta re-review (Claude Opus 5.5, high)

Attempt 2 is `ab83462b`; it was reviewed against the round-1 reviews at `9b4493c3`. This is a delta-only re-review (decision 112 (4)), round 2 of 2 (decision 130). It was read-only. Probes and mutants ran on a scratch copy under `.tmp/qcaps-rereview/` (now deleted). Every run went through `test_slot.py` with `ANTHROPIC_*` unset and `PYTHONNOUSERSITE=1`. The import origin was asserted to be the scratch `src`.

**Verdict: ACCEPT.** F1 is fixed as a class. F2 to F6 are fixed. No new P0-P2 finding. The four new findings are P3 and do not block.

## Per-finding verdicts

| ID | Verdict | Evidence |
|---|---|---|
| F1 (P2) | **Fixed (class)** | See the F1 section below. |
| F2 (P3) | Fixed | `observation_audit.py:2210` checks `text.isascii()` before any fold. Probe results: `a ſecond mug`, `a ﬁfth mug` and `twenty-ﬁfth` give None with `ordinal=True`. Mutant M-C (NFKC before the check) is killed. The cardinal sibling is unchanged code (N3). |
| F3 (P3) | Fixed; PM decision assessed below | `:2180-2181`. Mutant M-B (the hundreds sibling unguarded) is killed. |
| F4 (P3) | Fixed (tests) | `test_an_ordinal_above_the_reply_room_names_the_bound` covers `sixty-sixth`, `66th`, `hundred and first` and `999th`. There is also a property over 2..999. The probe gives `sixty-sixth` → `placement_reply_bounds` with ordinals on. |
| F5 (P3) | Fixed | `docs/architecture.md:70,73` and `prompts/README.md:30` now match the code: words 1-999, the hyphen in compound numerals, the F3 rule, and the visible-count reply bound. |
| F6 (P3) | Fixed | `a 1000th mug` and `a thousandth mug` give `count_beyond_grammar(..., ordinal=True)` True. `plan 1000th` gives `placement_count_beyond_grammar` with ordinals on and `count_unestablished` with ordinals off. Neither reading is ever counted. |

### F1 detail

Every path rejects a visible count above the box bound before computing `to_add`. Probe `probe_f1.py` covered totals 65, 70, 100, 127, 128, 129, 200, 500 and 999. For each total, visible counts were 63, 64, 65 and n-1. Listed boxes were `min(visible, 64)`, and new boxes were either the exact remainder or capped at 64.

- **Accepted cases:** only visible ≤ 64 with `visible + new == n`. Examples: 65/63 → 65; 100/64 → 100; 128/64 → 128. Collection `BAD = []`.
- **Visible count over the bound:** every visible count of 65 or more gives `placement_reply_bounds` with the detail `visible_count N; one reply lists at most 64 existing boxes`.
- **Remainder over the bound:** 128/63 gives `65 to add; one reply carries at most 64 new boxes`.
- **Totals over the reply room:** totals 129, 500 and 999 are refused at grouping with `N requested; one reply carries at most 128 boxes in total`.
- **Schema and parser:** they agree on `visible_count` 0..999. The probe shows schema `maximum` 999; the parser accepts 999 and rejects 1000 and -1.
- **Box lists:** the schema keeps `maxItems` at 64 for `existing_boxes` and `new_boxes`. The parser reads up to 999, so an unconstrained over-long list is named by `validate_placement` (`:3575-3604`) instead of spending a repair.
- **No client-side check:** there is no client-side jsonschema check (`qwen_client.py:640-700` passes the schema only as `response_schema`).

**Other paths.** Each of the following ends in a refusal and adds nothing:

- **Ordinal path:** `derive_selection` raises `ORDINAL_COUNT_MISMATCH` for `visible != n-1` before `validate_placement` (`automatic_placement.py:486`). The ordinal reply room of 65 keeps n-1 at 64 or less.
- **`derive_selection` itself:** `expected_count` (`:526`) is computed only after `validate_placement` has passed, so the visible count is at most 64. A test covers this path (`test_a_visible_count_above_the_reply_bound_is_the_named_bound_refusal[64, 70]`).
- **All other callers:** every other caller of `parse_placement_reply` validates immediately. These are `audit_service.py:521`, `auto_reference_synthesis.py:866` and `reviewed_placement.py:368,972`.

## New findings (all P3, non-blocking)

### N1 (P3, test oracle): the explore profile falsifies `test_every_ordinal_in_every_accepted_form_parses_to_its_value`

- **Probe:** `pytest tests/unit/test_quantity_caps_grammar.py tests/unit/test_quantity_caps_messages.py --hypothesis-profile=explore -n 2`. Result: 1 failed, 197 passed.
- **Falsifying example:** `n=100`, form `'a hundredth'`, lead `'a '`. The test then asserts `trusted_count('a a hundredth mug', 'mug', ordinal=True) == 100`; the parser returns None.
- **Root cause:**
  - `ordinal_forms(100..199)` includes the article spelling (`ordinal_words(n, article=True)`, `tests/unit/number_forms.py:110-111`, from `38c57405`).
  - `ORDINAL_LEADS` (`test_quantity_caps_grammar.py:64`) adds a second article.
  - The parser is right to refuse a double article. Only the oracle is wrong.
- **Impact:**
  - No product effect.
  - The default `ci` profile passed for the author. However, derandomized seeds depend on the test source, so a later edit can make Ubuntu CI fail on this.
- **Fix:** in that test, skip the article leads when the form starts with `"a "`. Alternatively, pair article forms only with the empty lead.
- **Siblings:**
  - The cardinal property uses `CARDINAL_LEADS`, which have no article, so `exactly a hundred mugs` is fine.
  - In the ordinal ASCII and duration properties the form is drawn without a lead. Clean.

### N2 (P3, test gap): mutant M-A survives at the visible boundary of 65

- **Mutant:** `observation_audit.py:3582` changed from `listed > MAX_EXISTING_INSTANCES` to `> MAX_EXISTING_INSTANCES + 1`. It **survives** the focused tests (292 passed).
- **Effect under the mutant:** an unconstrained reply with 65 visible and 65 listed for "100 cups" would be accepted with 35 new boxes. The arithmetic is right, but the reply exceeds the protocol bound.
- **Why the tests miss it:** the source is correct. The tests use 70, and the property draws visible counts from 0..999, so in 80 derandomized examples it did not hit 65.
- **Fix:** add `[65]` to the parametrisation of `test_a_hundred_cups_with_seventy_visible_names_the_reply_bound`, with 64 and 65 listed. Alternatively, add `@example` boundaries (64, 65) to the property.

### N3 (P3, unchanged code; F2 sibling on the cardinal reading)

- **Observation:** `trusted_count` returns a value for these texts:

  | Text | Value |
  |---|---|
  | `ſeven mugs` | 7 |
  | `ﬁve mugs` | 5 |
  | `twenty-ﬁve mugs` | 25 |

- **Cause:** `raw_text` is casefolded before the cardinal check (`:2212`), and the compat-numeric rule only inspects numeric characters.
- **Why it is fail-closed for ADD:**
  - I2 `_closed_alphabet` refuses these texts in `_bind_group`, as recorded in round 1.
  - `auto_reference_keywords.py:200` uses the count only to exclude a keyword (`count_unproven` or `count_zero`), not to authorize an edit.
- **Fix:** apply the same pre-fold `isascii()` check to cardinals, or run the raw check on the unfolded text.

### N4 (P3, reason precision)

- **Visible count above the total:** with a total of 10 and `visible_count` 65 or 70, the reason is now `reply_bounds` instead of `count_inconsistent` (`probe_f1.py` "over" rows). The detail is true, and nothing is added. Optional fix: check `visible_count > required_total` first.
- **Malformed beyond-grammar ordinal:** `a twenty-second thousandth mug` gives `count_beyond_grammar(..., ordinal=True)` True although the numeral is malformed. The substitute span `fifth` parses. The cardinal sibling `a thousand and twenty-second mug` already behaved this way. The function only classifies the reason, so this is not a wrong result.

## F3 assessment (PM decision pending user review)

- **Fails closed, and never terminally:**
  - With ordinals on, `twenty-second` and `thirty second` give `placement_count_unestablished`. That is the same code as `twenty-first` with ordinals off (`probe_f3.py` plan rows).
  - The automatic path raises `AutomaticRefusal("G02", automatic_add_count_unestablished)` (`automatic_placement.py:780-781`), exactly as for any unestablished count.
  - The human F4 path never reads ordinals, so it is unchanged.
  - No request that was supported before decision 278 is hidden: word-form ordinals were not read at all before `38c57405`.
  - Not traced: the job-state transition after `AutomaticRefusal`.
- **No new misreading:** the guard only returns None, so it cannot create a reading.
  - Guarded: every `<tens>` + `second` form, hyphenated and spaced (8 × 2), including the hundreds forms `one hundred twenty-second` and `two hundred and ninety second`.
  - Still counted: `hundred and second` and `hundred second` (102), `second` (2), `twelfth`, `twentieth`, `twenty-first`, `twenty-third`, `twenty-ninth`, `thirtieth`, `ninety-ninth`, `hundredth`.
  - Still counted: the digit forms `22nd`, `32nd`, `92nd` and `122nd`.
  - Still None: `twenty-minute`, `twenty-hour`, `thirty-day`, `second-hand` and `thirty seconds`.
- **Cardinals unaffected:** `twenty-two`, `thirty two`, `ninety-two`, `a hundred and twenty-two` and `twenty` parse. `twenty second mugs` stays None, as it did before.
- **Narrower rule:** I found no closed rule that keeps "a twenty-second mug" and refuses "a thirty-second timer". Both have the same form; only the noun's semantics (whether it can carry a duration) differ, and that needs a lexicon the author rightly declined to add.
  - **P3 suggestion:** give the refusal a specific detail, for example "a word-form ordinal ending in tens + second may be a duration; write 22nd". This steers the user to the digit form, which still works, instead of the generic `count_unestablished`.

## Probes and mutants

- **Probes:**
  - `probe_f1.py`: the total × visible matrix, visible counts above the total, and schema/parser agreement.
  - `probe_f3.py`: about 60 F2, F3 and F6 texts on both readings, grouping with ordinals on and off, and the 128..999 grouping refusals.
  - Both scripts are deleted.
- **Mutants** (`test_quantity_caps_grammar.py` and `test_automatic_add_selection.py`, `-n 2`):
  - **M-A:** visible/listed bound `+1`. **Survived** (N2).
  - **M-B:** F3 guard skips hundreds forms. Killed (2 failures).
  - **M-C:** F2 check after NFKC. Killed (6 failures).
- **Explore run, once:** 1 failed (N1, test oracle) and 197 passed. No source property failure.

## not_run

- **Full suite and CI:** PM-owned; Ubuntu CI is canonical.
- **Ruff, mypy, format:** no concrete suspicion; the author ran them once.
- **Author's focused batches:** same bytes, so superseded.
- **Explore run of `test_automatic_add_selection.py`:** the brief scoped the explore run to the property tests. That file's new F1 test is parametrized, not a property.
- **Live constrained decoding:** no model or network. That `maximum` 999 is honoured by llama.cpp strict `json_schema` is reasoned, not executed.
- **Job-state trace after `AutomaticRefusal` for F3:** not traced; the reason code was verified.

## Handoff

- **Current status:** re-review complete; ACCEPT.
- **What was already done:**
  - F1-F6 verified;
  - the F1 matrix and F3 probes;
  - 3 mutants;
  - one explore run.
- **What the next agent must do:**
  - The PM integrates.
  - Optionally batch N1 (the oracle fix, recommended before CI) and N2 into the next touch of this file.
  - N3 and N4, and the F3 detail suggestion, are optional.
  - Record the F3 trade-off as pending user review.
- **What must not be repeated:** the F1 matrix, the F3 probe set and the explore run on these bytes.
