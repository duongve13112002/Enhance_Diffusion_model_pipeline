> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX 20261023B: `test_c2n1_property_independent_modifier` fails on Ubuntu shard 1

- **Responsible role:** implementer (Sonnet 5.5). **Trivial:** no. **Requirements:** R-261 (CI gate); decision 130 (bug-class discipline).
- **Tree:** ROOT, branch `r3-batch-20261011` @ `9821e350`, work left UNCOMMITTED. `tests/support/bound_scope_inventory.json` is not touched.
- **Current status:** investigation done (read-only plus one scratch probe); Step 0 awaiting approval; no tracked file edited.

## Step 0 (decision 336)

### Findings so far (evidence)

| # | Finding | Evidence |
|---|---------|----------|
| 1 | Reproduced without Hypothesis: `_n1_slot("hundred", "nominal", "cup")` gives `[("entity", "a hundred cup")]`, `_n1_run` raises the same `ValidationError: 192 validation errors for _PlacementReplyWire` (`new_boxes.N.0/2 <= 1000`). Probe: `.tmp/r3ci2b/test_repro.py` (scratch, deleted before handoff). | local run, 1 failed |
| 2 | **Test-double bug, not production.** `tests/unit/test_missing_object_placement.py:6024` builds `[100 + 250*i, 500, 200 + 250*i, 600]` for `i in range(group.required_total)`; box `i >= 4` exceeds the 0-1000 wire (`PLACEMENT_COORDINATE_SCALE`). The double only ever met totals 1 to 3 before. | test line 6024; `observation_audit.py:4270` (`new_boxes` list of `_WireBox`) |
| 3 | A count of 100 reaching placement is by design: `observation_audit.py:3507-3512` refuses only `total > MAX_EXISTING_INSTANCES + MAX_ADDED_INSTANCES` (64 + 64 = 128) as `REPLY_BOUNDS`; 100 is inside, so a group with `required_total=100` is built. The later `validate_placement` refuses `to_add > MAX_ADDED_INSTANCES` fail-closed as `REPLY_BOUNDS` (`:4596-4614`), and `COUNT_GRAMMAR_MAX = 999` bounds the grammar (`:3487-3495`, `COUNT_BEYOND_GRAMMAR`). The `new_boxes` wire allows 999 boxes (`:4270`), so a 100-box reply is protocol-valid if its coordinates are. Not yet proved by execution: that the corrected double ends in `REPLY_BOUNDS`, not authorization (will be a tracked test). | source read, lines cited |
| 4 | **Why now (latent, not a widened word list):** `observation_audit.py` and the test file are byte-identical between `256f6b7f` and `HEAD` (`git diff --stat` lists neither). The word list `_N1_WORDS` is `st.text(a-z, 1..14)` plus a fixed sample; "hundred" comes from Hypothesis's local-constants feature, which draws strings from the string literals of every non-stdlib, non-site-packages module in `sys.modules` (`hypothesis/internal/conjecture/providers.py:325-372`, `constants_ast.py`). The pool depends on which modules are loaded (shard composition under xdist, new modules from the 48-file refverify merge), so the derandomized stream shifted. `-k c2n1` locally loads a smaller pool and passes (1996 passed). Earlier CI logs show the test PASSED (`.tmp/ci-logs/38898095231-u1.log` and others); the log of the `256f6b7f` run itself was not identified, so "passed in the `256f6b7f` run" is **not verified**. | git diff stat; hypothesis 6.168.3 source |

### Unknowns and failure modes

1. Other number words in the same pool ("thousand", "eighty one") or the sibling slots (`count`, `holder`, ...) may hit the same double limit or a real production defect; the sweep below decides.
2. The corrected double must keep the geometry of all existing tests (totals 1 to 3 use today's boxes) so no other expectation shifts.
3. The expected outcome for 65 to 128 is `REPLY_BOUNDS` from `validate_placement`, and for 129 to 999 a plan-level `REPLY_BOUNDS`; I will assert what the code does only after running it, and any other result is a finding, not a test to bend.

### Questions (at most 5; none blocking)

1. Fix at the double (grid tiling inside the 0-1000 wire for totals the old formula cannot hold) and add a regression sweep, leaving production unchanged? **Proposed: yes**, per finding 3, since production fails closed.
2. Also pin the falsifying example with `@example(word="hundred", slot="nominal", head="cup", upper=False)` on the property test? **Proposed: yes.**

### Plan

| Step | Change | Finish check |
|------|--------|--------------|
| 1 | In `_n1_run`, replace the inline box list by a helper `_n1_new_boxes(total)`: the old formula while the last box fits the wire, else a grid of at most 999 non-overlapping boxes inside 0-1000. | helper unit test: totals 1 to 999 all parse through `_reply_model` bounds |
| 2 | Tracked tests: the falsifying example; a parametrized sweep of count phrases (digits and words: 3, 4, 5, 63, 64, 65, 99, 100 "a hundred", "one hundred and one", 127, 128, 129, 999, 1000, "a thousand", "nine hundred ninety nine") through `_n1_run`, asserting never authorized beyond 64 added plus named code (`REPLY_BOUNDS` / `COUNT_BEYOND_GRAMMAR`), for `nominal`, `count`, `holder` slots; `@example` on the Hypothesis property. | tests fail on the old double (mutant: restore old formula) |
| 3 | Run focused tests via the slot limiter at `-n 2`, once with `--hypothesis-profile=explore`; Ruff once (format check + lint). | outputs quoted in the report |
| 4 | Delete `.tmp/r3ci2b/`; report. | scratch gone |

**Configuration impact:** None. A test-only change; no runtime value, default, path or model changes (CLAUDE.md section 5). Retained literals in the changed lines (`100`, `250`, `1000`) are `test-only`, the wire scale being `protocol-bound` (`PLACEMENT_COORDINATE_SCALE`).

**Research evidence:** pydantic wire model and Hypothesis constants behaviour verified in installed source (6.168.3), cited above; no external API involved.

**Not run so far:** the property test with `--hypothesis-profile=explore`; Ruff; mutants.

## Steps

PM approved ("go; fix the double, production unchanged; explicit count-100 assertion"). Only `tests/unit/test_missing_object_placement.py` changed.

1. Added `_n1_new_boxes(total)` (old strip for totals 1 to 4; 8x8 grid of 105x80 boxes up to `MAX_ADDED_INSTANCES`; 25-column grid of 30x15 boxes up to 999) and used it in `_n1_run`; added `@example(word="hundred", slot="nominal", head="cup", upper=False)`.
2. Measured the production outcome per count (scratch probe, deleted): n <= 64 authorized with total n; 65-128 planned and `REPLY_BOUNDS` from `validate_placement`; 129-999 unplanned `REPLY_BOUNDS`; >= 1000 `COUNT_BEYOND_GRAMMAR`; so production fails closed and is unchanged. Count 100 ("a hundred cup") is therefore refused as `REPLY_BOUNDS` (64 new boxes per reply, `observation_audit.py` `MAX_ADDED_INSTANCES`), pinned by `test_c2n1_count_of_one_hundred_is_refused_as_reply_bounds`.
3. Tracked tests: `test_c2n1_double_boxes_stay_on_the_wire` (12 totals), `test_c2n1_large_counts_are_placed_or_refused_by_name` (19 phrases x plural/bare x case, expected values from `_n1_count_outcome`, which derives them from the named limits), the count-100 test.

## Checks

- Whole file `tests/unit/test_missing_object_placement.py` via the slot limiter, `-n 2`: 3686 passed.
- `-k c2n1 --hypothesis-profile=explore -n 2`: 2085 passed.
- Ruff once: `ruff format --check`: "1 file already formatted"; `ruff check`: "All checks passed!".
- Mutant (scratch copy, old formula restored via `if True:`): 55 failed, 2030 passed (killed). Other mutants: `not_run`, one mutated line.

## Configuration audit

None (test-only). Literals in the changed lines: grid sizes and box coordinates `test-only`; 1000 via `PLACEMENT_COORDINATE_SCALE` `protocol-bound`; 64/128/999 via `MAX_ADDED_INSTANCES`, `MAX_EXISTING_INSTANCES`, `COUNT_GRAMMAR_MAX` `protocol-bound`.

## Not run / open

- Full suite and Ubuntu CI shard 1 (the PM's CI run is canonical). The `256f6b7f` run's own log was not identified, so "passed in that run" is unverified; earlier runs passed.
- Decision-130 note: bug class is "test double assumes a small required_total"; siblings probed above (digits, words, case, plural/bare, 63 to 1001). No other double builds boxes from `required_total`.
