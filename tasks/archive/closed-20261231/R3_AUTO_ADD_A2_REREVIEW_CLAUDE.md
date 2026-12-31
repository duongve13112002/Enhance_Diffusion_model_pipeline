> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-AUTO-ADD attempt 2, delta re-review (Opus, `opus-rereview-autoadd`, round 2 of 2)

Reviewer: Claude Opus 5.5, effort high. Base `2e9d3d94` (attempt 1 + reviews), head `5cc967ef`. R-163, R-190, R-193..R-195; user decision 276 (ordinals, count from trusted text only). Configuration impact: None (review only). Read-only; probes and mutants ran on a scratch copy of the head bytes (`.tmp/autoadd-rerev/copy`, import origin asserted), since deleted.

**Verdict: ACCEPT**, with one recorded residual (N1, fail-closed narrowing of R-195 that needs a user decision) and three nonblocking P3 test gaps. No P0/P1, nothing on authorization or data loss.

## Per-finding status

| Finding | Status | Evidence |
|---|---|---|
| Claude F1 (plural guard read model-named `group.target`) | Fixed as a class | `automatic_placement.py:368` `_total_established` is now an allowlist over trusted ledger text: ordinal, a `trusted_count`, or every group requirement `trusted_singular` (needs `a`/`an`). Probe over real C2 grouping, both flag values: apples/apple, the cats/cat, candles, glasses, buses, dice, cacti, sheep, fish, deer, apples/apples, apple/apples, "there are mugs", "the table has mugs" all `established=False`; "a dozen/few/pair of/lot of" terminal `placement_count_unestablished`; "a hat"/hats, "an apple", "there is a mug" established. Mixed group "a mug"+"mugs" (one group, indices 0,1) correctly False. |
| Claude F2 (ordinals terminal) | Fixed (with N1 below) | Decision 276 implemented behind `review.automatic_add.ordinal_requests`; `:465-468` require `visible_count == n-1`, one placement. |
| Claude P3-1 (reason label) | Fixed | New distinct reasons `automatic_add_count_unestablished`, `automatic_add_ordinal_count_mismatch`, `automatic_add_text_unsupported`. |
| Claude P3-2 (two-reason ordinal test) | Partial | Ordinal test now asserts one reason; the new `test_non_ascii_requirement_never_yields_a_guessed_count` (`test_automatic_add_selection.py:390-412`) accepts `{TEXT_UNSUPPORTED, PROPOSAL_INVALID}` (P3-A). |
| Claude P3-3 (mutant MA, registry automatic-mode) | Fixed | `test_registry_refuses_a_stored_record_on_a_non_automatic_job` / `..._resolves_the_same_record_on_an_automatic_job`; implementer M10 killed. |
| Claude P3-4 (mutant MC, receipt `source_sha256`) | Fixed | Receipt tamper and bundle-mismatch parametrisation include `source_sha256`; M11 killed. |
| Claude P3-5 (capability id) | Justified, accepted | Live capability compared at `reviewed_authorizations.py:1636` and `:1732`. |
| Claude P3-6 (README cap 2, test name) | Fixed | README and rename in the diff. |
| Gemini F1 (multilingual plural fails open) | Fixed as a class | `_closed_alphabet` ASCII-only; `_text_reason` maps to `automatic_add_text_unsupported`. Probes: "thêm những quả táo vào đĩa", unaccented "them nhung qua tao vao dia" (targets "qua tao", "tao"), "nhung qua tao", "a qua tao", "a second táo", Cyrillic "ѕecond", fullwidth "ｓecond"/"２nd", soft hyphen: all terminal, none reach placement. |
| Gemini F2 (`StopIteration` on empty regions) | Fixed | `automatic_placement.py:495` `len(host_ids) != 1`; tracked test with empty `placement_regions`. |
| Gemini F3 (ordinal narrowing) | Fixed, residual N1 | See N1. |
| PM 1 (allowlist, non-English, property) | Met | As F1 / Gemini F1. Gap P3-B (MX1 survives). |
| PM 2 (closed ordinal, n-1, one placement, tests, F4 not widened) | Met, residual N1 | 0/1/2-visible, above-cap, property and `test_the_human_f4_path_never_accepts_ordinal_text` present. Property uses an invalid cap (P3-C). |
| PM 3 (`!= 1`) | Met | `:495`. |
| PM 4 (mutant tests, capability id, README) | Met | As P3-3..P3-6. |

## Regression checks on changed lines

| Check | Result |
|---|---|
| Count never from model-named text | Holds. Total requires a trusted count, ordinal or determiner in the ledger text. "a second mug" with target "second mug", "a second red mug"/"red mug" terminal. |
| Non-English or mixed script never reaches placement | Holds (rows above). |
| Ordinal edges | Ordinal: "a second mug" (target mug or mugs, total 2), "a SECOND mug", "a 2ND mug.", "an eleventh", "a eleventh", "a 12th", bare "second mug", "there is a second mug", "a second opinion" (adds at most one; benign). Terminal: 13th, thirteenth, twentieth, 2th, 2st, 3nd, 22nd, 02nd, second-hand, "a second hand mug", "the second mug", another, one more, "a second mug with 2 handles", "a second second mug", her/my second mug, a first mug, "a third of a mug", a half mug. Flag off: all ordinals unestablished. |
| Arithmetic | `visible == n-1` enforced; exactly one placement; bounded by `max_placements` and `max_added_instances`. |
| `ordinal_requests` setting | `config.py:5122` `StrictBool`, required (no default via `require_explicit_profile`); invalid 1/"true" refused; override-to-False test; set in `dev.yaml`, `linux-h200.yaml`, `r3-gen-8gb.example.yaml`, `correction.example.yaml`. Internal `ordinal_requests=False` defaults in `PlacementLimits` / `placement_limits*` are fail-closed for the human F4 path, not hidden deployment defaults. |
| Empty `placement_regions` | Terminal, no exception. |

## New findings

**N1 (residual, fail-closed narrowing of R-195; needs user decision).** `automatic_placement.py:465` refuses an ordinal when `n > max_placements`, but an ordinal always requests one placement. R-195 (`tasks/REQUIREMENTS.md:228`) caps "the count" of requested placements. Cardinals have no such check (`expected_count = required_total - visible`), so "there are exactly 4 mugs" with 3 visible places one, while "a fourth mug" with 3 visible returns `automatic_add_count_above_cap` under the committed cap 3. Since `max_placements` is `Field(ge=1, le=8)` (`config.py:5113`), ninth..twelfth and 9th..12th (8 of 22 forms) are unreachable under every valid profile. Proof (scratch probe, 5 passed): `max_placements=9` raises `ValidationError`; "a fourth hat" with 3 visible under cap 3 gives `automatic_add_count_above_cap`; under cap 8, n=4 places one; n=9 and n=12 are above cap under cap 8. Impact: valid user requests are refused, never wrongly placed. The implementer flagged this as "PM decision pending user review" and `config.py:5121` documents it. Minimal fix: drop the `n > max_placements` check (`to_add == 1` is already bounded by `max_added_instances`, visible by `MAX_EXISTING_INSTANCES`), or get explicit user approval for the narrower meaning. The PM must not mark R-195 ordinals fully met until then.

**P3-A.** `test_automatic_add_selection.py:412` accepts two reasons for non-ASCII text, which is the same pattern as attempt-1 P3-2. MX3 is killed only by the synthetic-code mapping test. Fix: assert `REASON_TEXT_UNSUPPORTED` exactly.

**P3-B.** Mutant MX1 (`_total_established` `all(` → `any(`, `automatic_placement.py:389`) **survived** 106 tests (selection, runtime). The mixed group "a mug" + "mugs" is reachable (probe: one group, indices (0, 1), total 1, head `established=False`), so the mutant would add exactly one object for a request that includes "mugs". The code is correct; the gap is a missing tracked test. Fix: add that two-requirement group as a terminal `automatic_add_count_unestablished` case.

**P3-C.** `test_ordinal_places_one_only_with_exactly_n_minus_one_visible_property` (`:478-484`) uses `limits(max_placements=12)` through `model_copy`, which bypasses the `le=8` validation, so it exercises a state no valid profile can reach. Related: mutant MX2 (drop `("an",)` from `_ORDINAL_LEADS`, `observation_audit.py:1052`) **survived** 3719 tests, because every parametrised ordinal uses "a". Its impact is fail-closed ("an eighth mug" refused). Fix: use a validated cap ≤ 8 and add "an eighth mug".

## Implementer notes judged

| Note | Judgement |
|---|---|
| Ordinals 2..12 only | Acceptable fail-closed bound (13th+ terminal, never mis-placed). Moot above 8 because of N1 + `le=8`. |
| "fourth" terminal under cap 3 | Narrowing of R-195, not a safety residual (N1). |
| "the mug" / bare "mug" terminal | Acceptable fail-closed residual: number-neutral text is the allowlist's intended refusal; the user can write "a mug". |
| `test_r3_gen_8gb_profile::test_example_differs_from_dev_only_in_the_documented_fields` already fails at base | Verified: fails identically at `2e9d3d94` and `5cc967ef` (differing item `editor` / `openai_images_routes`, same `-vv` output). Pre-existing; not this task. |

## Commands and results

All runs go through `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B .../tools/agent-workflow/test_slot.py -- <venv python> -B -m pytest -n 2 -p no:cacheprovider`, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to `<scratch>/copy/src`, and basetemp/TEMP/TMP under `<scratch>/copy/.tmp/`. The import origin was asserted to be the copy.

- **Focused suite** (8 `test_automatic_add_*.py`, `test_missing_object_placement.py`, `test_requirement_runtime.py`, `test_reviewed_placement_properties.py`, `test_evidence_hash_scopes.py`): **3943 passed in 146.88s**. An earlier run had its basetemp outside the copy's project root, which produced 42 `ProjectPathError` failures (a harness error, discarded); only the contained rerun counts.
- **Base-claim check:** profile test run at base and head. Both fail identically.
- **Probes** (scratch only): grouping/establishment rows, cap probe (5 passed), mixed-group probe (6 passed).

## Mutants (scratch copy, focused tests, `-x`, restore verified with `cmp` against head)

| ID | Mutation | Tests | Result |
|---|---|---|---|
| MX1 | `automatic_placement.py:389` `all(` → `any(` | selection, runtime | **survived** (106 passed), P3-B |
| MX2 | `observation_audit.py:1052` drop `("an",)` | selection, missing_object_placement, reviewed_placement_properties | **survived** (3719 passed), P3-C |
| MX3 | `_text_reason` always returns `default` | selection, runtime, requirement_runtime | killed (`test_text_outside_the_english_grammar_is_terminal_with_a_specific_reason[thêm…]`) |

## not_run

- Ruff / mypy: author ran them once (decision 111); no concrete suspicion.
- Full suite / CI: canonical on Ubuntu CI after PM push; worktrees never run the full suite.
- Live VLM / GPU: out of scope (no model loading).
- Hypothesis `explore` profile: not run, to stay within the round-2 time budget; derandomized `ci` profile ran inside the focused suite.

## Handoff

- **Current status:** attempt 2 accepted at round 2 with residual N1 (user decision) and P3-A/B/C (test gaps).
- **What was already done:** per-finding verification, regression probes, focused suite (3943 passed), 3 mutants, base-claim check.
- **What the next agent must do:** PM: record N1 in `tasks/STATUS.md` as pending user review (drop `automatic_placement.py:465` check or approve narrower semantics); optionally schedule P3-A/B/C as a small test-only follow-up.
- **What must not be repeated:** the focused suite, the probe rows above, MX1-MX3, the base-claim check on the same bytes.
