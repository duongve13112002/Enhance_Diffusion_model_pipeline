> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-QUANTITY-CAPS phase 2 attempt 1, first review (Claude Opus 5.5, high)

Attempt `38c57405` (base `7f35cf3e`). Single-pass review (decision 112) under decision 278 and R-190, R-193, R-194, R-195. Read-only. All probes and mutants ran on a scratch copy under `.tmp/qcaps-review/` (deleted). Every run went through `test_slot.py`, with `ANTHROPIC_*` unset, `PYTHONNOUSERSITE=1`, and the import origin asserted to be the scratch copy.

**Verdict: RETURN.** One P2 (F1). The P3 findings do not block.

## Findings

### F1 (P2, blocking): the reply schema caps `visible_count` at 64; above that, an honest reply is either refused unnamed or adds too many

- **Where:**
  - `src/image_correction/observation_audit.py:3114` (JSON schema `visible_count` `maximum: MAX_EXISTING_INSTANCES`);
  - `:3284` (`StrictInt le=MAX_EXISTING_INSTANCES`);
  - `:3545-3556` (`validate_placement` names only `to_add > 64`);
  - `:2857`: the cardinal `reply_room` is 128, so totals 65..128 pass grouping.
- **Probe 1 (reproduced):**
  - Input: ledger "100 cups on the table" (and 70, 128); reply `visible_count` 70 with 70 `existing_boxes`.
  - Observed: `parse_placement_reply` raises a plain `ValidationError` on `['existing_boxes', 'visible_count']`.
  - Production mapping: `audit_service.py:512-518` turns it into `placement_response_invalid`; `automatic_placement.py:481-483` turns it into `automatic_add_proposal_invalid`. One schema repair is spent first.
  - Expected: `automatic_add_reply_bounds` naming 70 and 64. This is required by:
    - phase-1 change item 4 (A7 `visible_count`);
    - P2.1 invariant 5 ("the only refusals are feasibility, the named capability limit, and the named reply bound");
    - pre-mortem class 4;
    - decision 278.
  - `tests/unit/test_quantity_caps_grammar.py:429-439` locks in the unnamed failure.
- **Probe 2 (reproduced decision; the forcing is reasoned):**
  - Why the VLM is forced: the profiles run `structured_output: json_schema` with `strict: True` (`configs/dev.yaml:66`, `configs/linux-h200.yaml:55`, `qwen_client.py:334-340`). A decoder that enforces `maximum`/`maxItems` cannot emit `visible_count` 70. The best honest reply is 64 visible plus `100 - 64 = 36` new boxes.
  - Observed: `decide(...)` accepts that reply with no codes and 36 new boxes. With 70 cups actually in SOURCE, the edit leaves **106** cups for "100 cups".
  - Expected: a named refusal. R-195 says "exactly the requested number".
  - Before this change, totals were at most 19 with visible at most 16, so the over-add was at most 1. Now it reaches 63 (n=128, 127 visible).
- **Impact:**
  - It is a wrong count, authorised from the protocol's own truncation of an observation, which is a silent truncation decision 278 forbids.
  - Without schema enforcement it is an unnamed refusal with the wrong reason code.
  - The job still ends `completed_unverified` (never passed), so it is not P1.
- **Minimal fix:**
  - Let `visible_count` carry the real count: schema `maximum` and `le` = `COUNT_GRAMMAR_MAX`. Keep `existing_boxes` `maxItems` at 64.
  - In `validate_placement`, before the `len(existing_boxes) != visible_count` check, add: `visible_count > MAX_EXISTING_INSTANCES` → `REPLY_BOUNDS`, detail "{visible} visible; one reply lists at most 64 existing boxes".
  - Mirror this in `derive_selection`.
  - Tests:
    - a 70-visible reply is named;
    - the 64-visible / 36-new over-add case for a 70-visible scene cannot be expressed silently, because the VLM can now say 70;
    - replace the schema-failure test for `existing_boxes`.
- **Bug class:** protocol bound truncating an observed quantity (the reply schema bounds an observation, not a proposal).
- **Siblings probed:**
  - `new_boxes` maxItems 64: honest truncation gives `to_add > 64`, named correctly at `:3552`. Clean.
  - Ordinal: `reply_room` 65 keeps n-1 at 64 or less. Clean.
  - Totals above 128 are refused at grouping with a named reason. Clean.
  - `scene_objects` 8 and keep items 16 are context lists, not the user's count. Not affected.

### F2 (P3): the ordinal raw-ASCII check runs after `casefold()`

- **Where:** `observation_audit.py:2191`, `:2209-2212`.
- **Input:** "a ſecond mug", "a ﬁfth mug", "a twenty-ﬁfth mug".
- **Observed:** `trusted_count(..., ordinal=True)` returns 2, 5 and 25, because `"ſ".casefold() == "s"` and `"ﬁ".casefold() == "fi"`.
- **Why it is not a wrong result:**
  - I2 `_closed_alphabet` on the raw text refuses these in `_bind_group` (`:2762`, `:2777`; probe: `closed=False`) before any count is used.
  - `ledger_ordinal` (`:2316`) only selects a reason code.
  - Fail-closed, so NFKC or casefold cannot manufacture an authorization.
- **Expected:** match the comment "an ordinal is plain ASCII in its raw spelling" and `test_an_ordinal_is_plain_ascii_in_its_raw_spelling`.
- **Fix:** take `raw_text = text.strip().casefold()` only after asserting `text.isascii()`, or check the raw spans of the un-folded text. Add "ſ" and "ﬁ" cases to the test.

### F3 (P3): ordinal duration and other phrases are read as ordinals

- **Input:** "a thirty-second timer" gives 32; "a twenty second clip" gives 22. Siblings already present before this change: "a second hand watch" (target "hand watch") gives 2; "7 cm mugs" (target "cm mugs") gives 7.
- **Why it is gated:** O1 requires exactly n-1 visible "timer" instances, and the human F4 path never reads ordinals.
- **Fix:** document it as a residual in R3-auto-add.md, or exclude "<tens> second" before a noun.

### F4 (P3, test gap): surviving mutant R2

- **Mutant:** `_bind_group` ordinal `reply_room` `+1` changed to `+MAX_ADDED_INSTANCES` (`:2857`) survives the focused tests.
- **Effect:** an ordinal of 66..128 passes grouping and then fails at the schema or with an ordinal mismatch, still fail-closed, but the code is no longer `REPLY_BOUNDS`.
- **Fix:** add a test that "a sixty-sixth cup" names "66 requested; one reply carries at most 65 boxes in total".

### F5 (P3, docs): `docs/architecture.md:70` still states the old grammar

- **Where:** the unchanged count bullet says "exactly one cardinal (ASCII digits 1-999 or one through twelve)".
- **Conflict:** the changed bullet two lines above, and the code (`_cardinal_words`, words 1..999), contradict it.
- **Fix:** say "digits or number words 1 to 999, one contiguous numeral".

### F6 (P3): the beyond-grammar name is incomplete for ordinals

- **Input:** "a 1000th mug" and "a thousandth mug".
- **Observed:** they end `count_unestablished`, not `count_beyond_grammar`.
- **Assessment:** fail-closed, and the reason is only less specific. Optional.

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Grammar fail-closed (Unicode, dashes, NBSP, fullwidth, superscripts, circled, Arabic-Indic) | clean | `probe_grammar.py`, 120+ cases; every adversarial case returned None or was blocked by I2 |
| Leading zeros, "1,000", 1000+, beyond-grammar naming | clean (F6 P3) | "007", "01", "1,000" give None; "1000" and "a thousand" give beyond=True |
| Negation, bounds, ranges, approximations, several, dozen, pair, zero | clean | all None |
| Two numbers or nouns ("twenty mugs and one plate", "five and two mugs", "ten one", "a hundred and 5") | clean | all None; mutant R1 is equivalent (reasoned: `_cardinal_words` accepts "and" only after "<unit> hundred") |
| Brands and units, "a second hand watch", "wait a second", "two-tone" | clean / pre-existing (F3) | "7up" and "two-tone" give None; "wait a second" gives None |
| Can NFKC or casefold manufacture a count? | clean (F2 P3) | I2 raw check in `_bind_group` refuses before counting |
| Ordinal arithmetic: n-1 visible, new-box count, n above 64 | clean (F4 test gap) | `reply_room` 65; the ordinal adds exactly one |
| Cardinal reply room 65..128 | **F1 P2** | `probe_reply.py`, `probe_overadd.py` |
| Named limits: number plus limit, no user text | clean except F1 | `test_quantity_caps_messages.py`; A10, E1, `_room_detail` messages read |
| Hidden caps, A13 and E2 clamps | clean | A13 is unclamped; `route_window` raises; `config.py:7389` makes E2 unreachable in a validated profile |
| Record, config and policy hashes, old record refused | clean | `test_a_stored_record_that_still_carries_a_removed_limit_is_refused` (strict decode); the settings hash changes because fields were removed |
| Stale-scope list | clean | task file §3 plus the Phase 2 stale list (schema, prompt `max_new_objects`, reason codes, record, hashes) |
| Reason registry and R-190 | clean | `AUTOMATIC_ADD_REASONS`, `_PLACEMENT_CODE_REASONS`, `wp8_grounding.py:85-86`; `contracts/` never listed automatic-add reasons |
| Resource bounds (64 boxes, overlap O(n²) at 64, payload) | clean | lists are bounded by the schema; overlap work is at most 128² pairs |
| Configuration audit and literal classes | clean | 64 and 999 are protocol-bound with the reason at `:850-857`; removed keys are rejected (`test_automatic_add_config.py:136`) |
| Security, secrets, lifecycle | clean | no new I/O, processes or credentials; `.secrets/` not touched |
| Tests overclaim? | F1, F4 | `:429-439` asserts an unnamed failure as the intended contract; `:366-376` covers `to_add > 64` only with a one-box reply |
| Docs vs code (R-195, architecture, R3-auto-add, N056, N068, prompts and configs README) | F5 P3; F1 contradicts "always naming the requested number and the limit" | diff read |

## Probes and mutants

- **Explore profile:** `pytest tests/unit/test_quantity_caps_grammar.py tests/unit/test_quantity_caps_messages.py --hypothesis-profile=explore -n 2`. Result: **155 passed** (14 s, 2000 examples per property), with no property failure.
- **Probes:**
  - `probe_grammar.py`: cardinal and ordinal matrix;
  - `probe_reply.py`: F1 ValidationError for 70/100, 66/70 and 65/128, plus the F2 casefold cases;
  - `probe_overadd.py`: F1 accepted 64 visible + 36 new, giving 106;
  - inline mixed-numeral and duration probe (F3).
- **Mutants** (focused: the grammar, messages and selection tests; `-n 2`):
  - **R1:** "and" joins any numeral (`:2085`). Survived; equivalent (reasoned above).
  - **R2:** ordinal `reply_room` +64 (`:2857`). **Survived** (F4).
  - **R3:** compatibility-numeral length `== 1` changed to `<= 2` (`:2215`). Killed.

## not_run

- Full suite: Ubuntu CI is canonical, and worktrees never run it.
- Ruff, mypy, format: no concrete suspicion; the author ran them once.
- The author's focused batches: same bytes, so superseded by the delta probes.
- Live llama.cpp constrained decoding for F1 probe 2: no model or network. Enforcement of `maximum`/`maxItems` is reasoned from strict `json_schema` mode, not executed.
- Trace of `image_generation_client` detail propagation, `qwen_client.py:805` and `openai_images_editor.py:1242`: these are the author's `not_run` items, also not traced here, and outside the ADD count path.

## Handoff

- **Current status:** first review done; RETURN on F1.
- **What was already done:** grammar, ordinal, record, docs and config review; explore-profile Hypothesis run; 3 mutants.
- **What the next agent must do:**
  - fix F1 with tests;
  - optionally fix F2-F6;
  - the delta re-review then checks only F1 (and any P3 fixes).
- **What must not be repeated:** the grammar matrix and the explore run on unchanged grammar code.
