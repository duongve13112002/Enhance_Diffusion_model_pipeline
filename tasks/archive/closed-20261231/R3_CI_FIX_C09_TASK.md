> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 CI fix C09: A2 planner-contract fixtures

Branch: `r3-ci-fix-c09` at `86932ef8`, worktree `.tmp/worktrees/r3-codex-worker`. Requirements: R-261 (unverifiable never passes).

## Goal

In CI run 45002694302 about 300 nodes failed on one cause. Commit `cbebd5be` (2026-11-09, audit fix A2, decisions 628-633, planner wire v13 and prompt V27) changed the requirement ledger on purpose:

- A planner item must be **model-authored atomic**: `item.atomic is True`.
- Each item needs an **exact bound quote** (decision 631, exact NFC).
- Otherwise the item gets `segment_not_atomic` (`src/image_correction/requirement_ledger.py:1601`; diagnostics at 2152-2160), and the ledger is `COMPLETE` only when there are no diagnostics (2418).
- The same commit removed `max_atomic_excerpt_units` and the quote-length atomic inference.

Old fixtures send `contract_version "2"` payloads with no `atomic`. Their tests therefore see `NEEDS_REVIEW`, `plan_untrusted`, `planner_unavailable` or `ObservationAuditError ... complete ledger`.

The fix goes on the test side:

- a shared planner-payload builder in `tests/support`, which writes the payload a model would author (`atomic`, bound quotes, the current contract version);
- the affected test files, migrated to use it.

## Families (CI counts, from `.tmp/ci-triage/R3_CI_TRIAGE_45002694302.md` row C09)

| Family | Nodes |
|---|---|
| removal_requested_edit | 51 |
| text_e2d_review | 47 |
| text_expectations | 44 |
| text_binding | 32 |
| change_kind_plan | 31 |
| removal_change_kinds | 16 |
| merged_vlm_repair_edit_flag | 16 |
| planner_v7_interactions | 15 |
| planner_obs_text_paths | 14 |
| claude_ledger_recheck | 10 |
| correction_gate | 4 |
| edit_rewrite_gate | 4 |
| observation_not_applicable | 3 |
| reviewed_placement_planning | 3 |
| others | 1-2 each |
| test_requirement_runtime (`_max_atomic_excerpt_units` attribute) | 2 |

Only 1 node was reproduced individually. The rest match by diagnostic code alone, so some may hide a second cause.

## Binding constraints

- **Never weaken the A2 refusal.** For every family keep at least one test proving that a non-atomic or unbound item still ends `NEEDS_REVIEW` or refused. If a family's only test of that refusal is being migrated, add a refusal test before you migrate it.
- **The builder writes what a model would author.** Never set `atomic: true` on an item whose quote is not exactly in the prompt, and never fabricate a quote that is not a substring of the prompt (exact NFC).
- **Second causes.** A node that still fails after migration has a second cause. Report it with its cause; do not paper over it.
- **No source change.** If a family needs a source change to pass, stop and report it as a product finding.

## Pre-mortem

The Gemini pre-mortem runs in parallel. Its catalogue will be copied to `.tmp/c09fix/` in this worktree before the go.

## Step 0

Status: Step 0 written; waiting for PM approval. No file outside this task file and `.tmp/c09fix/` has been changed. HEAD `86932ef8`.

### 0.1 Measured baseline (one run, 21 files, HEAD 86932ef8)

Command: root `test_slot.py -- .venv python -X faulthandler -m pytest -n 2 -p no:cacheprovider -o pythonpath=<wt>/src --basetemp=<wt>/.tmp/c09fix/bt -q -rf` over the 21 files below (script `.tmp/c09fix/run_families.sh`). Result: `317 failed, 483 passed in 32.21s`. A second run with `--tb=short` gave the same `317 failed, 483 passed` (36.12s), so the set is stable. Raw output `.tmp/c09fix/step0_run.txt`, `.tmp/c09fix/step0_short.txt`.

| Family file | failing nodes (this run) | CI count (triage) | first failure line (measured) | diagnostic | A2 only? |
|---|---|---|---|---|---|
| test_removal_requested_edit | 60 | 51 | `test_removal_change_kinds.py:91 assert NEEDS_REVIEW is COMPLETE` (build via `flagged_ledger`) | `segment_not_atomic` (payload `contract_version "2"`, no `atomic`) | yes (shares `build`) |
| test_text_e2d_review | 47 | 47 | `:191/:202/:265/:178 assert 0 == 1 / () == ('text_carrier_kind_invalid',) / False`; `:137 'planner_repair_changed_text' in {planner_binding_unbound, planner_segment_not_atomic, planner_segment_uncovered, trusted_ledger_incomplete}` | ledger codes in the message are exactly the A2 set | probable; the fixtures are `test_text_binding.body` and `test_merged_vlm_repair_edit_flag.item` |
| test_text_expectations | 42 | 44 | `:98 assert [] == [('absent','SALE')]`; `plan(...)` returns `planner_unavailable` instead of `expectations`/`problems` | untrusted ledger -> no plan | probable (shares `test_text_binding.ledger`) |
| test_text_binding | 33 | 32 | `:153 assert 0 == 1` (`unbound_text_items`), `:408 'plan_untrusted' == 'repair_changed_text'` | already `contract_version "3"` but items have no `atomic`/`coverage_complete`/`depends_on` | yes; second cause possible in the unbound-text tests (an item that is intentionally unbound) |
| test_change_kind_plan | 31 | 31 | `:105 assert NEEDS_REVIEW is COMPLETE` (own `ledger`/`payload`, `contract_version "2"`) | `segment_not_atomic` | yes |
| test_removal_change_kinds | 22 | 16 | `:91 assert NEEDS_REVIEW is COMPLETE` (own `build`, `"2"`) | `segment_not_atomic` | yes |
| test_merged_vlm_repair_edit_flag | 16 | 16 | `:139 assert ('plan_untrusted' is None)` | its `item()` sets `atomic: True` and `coverage_complete: True` but no `depends_on` on negative/event items -> "Model dependencies are missing" (`binding_unbound`, requirement_ledger.py:1612) | **second cause confirmed by reading**: missing `depends_on` (and `covered_by` on a flagged event, :1618) |
| test_planner_v7_interactions | 15 | 15 | `:235 'plan_untrusted' == 'repair_raised_edit_flag'` | same fixture as the row above | same second cause |
| test_planner_obs_text_paths | 14 | 14 | `:117 ValueError: not enough values to unpack (expected 1, got 0)` (`issue_rows(analysis, "text_unbound")`) | the planner reply is not atomic, so the text issue row is not produced | probable |
| test_claude_ledger_recheck | 10 | 10 | `:121 None == 'twilight, a red fox, no hat'`; reason `requirement_dropped` instead of `candidate_ledger_untrusted`; `KeyError 'claude_ledger_recheck'` | untrusted candidate ledger | probable; 10 are in the PM known list |
| test_reviewed_placement_planning | 5 | 3 (+1) | `:210 None is PlacementCode.CONFLICTS_WITH_NEGATION` | ledger incomplete | probable |
| test_edit_rewrite_gate | 4 | 4 | `:279 assert (None is not None)` (bundle None) | unverified | unverified |
| test_correction_gate | 4 | 4 | `:658 Regex 'ledger hash' vs 'review bundle requirement ledger is incomplete'`; its own payload already has `atomic` + `coverage_complete` | second cause likely (some payload row lacks `depends_on`/quote) | unverified |
| test_observation_not_applicable | 3 | 3 | `observation_audit.py:261 ObservationAuditError ... complete ledger` | incomplete ledger | yes |
| test_observation_audit | 2 | 2 | `:162` payload has `contract_version "2"` | incomplete ledger | yes |
| test_requirement_runtime | 2 | 2 | `:701/:715 AttributeError: ... no attribute '_max_atomic_excerpt_units'` | removed attribute; `config.py:5412` refuses the key on purpose | yes: drop the dead attribute asserts; the refusal is already tested at `test_config.py:2473` and `test_a2_model_intent.py:761` (to confirm) |
| test_planner_attempt_detail_merged | 2 | 2 | `:52 'plan_untrusted' == 'repair_raised_edit_flag'` | same fixture as merged_vlm_repair_edit_flag | same second cause |
| test_generation_correction_adapter | 2 | 2 | `:936 bundle_sha256 None`; auto-reference reason `auto_reference_negation_scope_unproven` | not the A2 diagnostic from this line | **second cause likely** (negation-scope evidence), report only |
| test_requirement_reconciliation | 1 | 1 | `ValidationError: v1 ledger contains fields outside the v1 schema` | schema, not A2 | **not C09** (second cause) |
| test_planner_flag_replay | 1 | 1 | `:83 fragment in _PLANNER_SYSTEM_TEXT` (prompt text) | prompt text, not A2 | **not C09** (second cause) |
| test_reviewed_authorizations | 1 | 1 | `:234 encode(...) == expected` byte diff | pinned digest (C11) | **not C09** |

Total 317 (21 files). "A2 only" counts are `by reading` unless the row says measured; nothing is claimed beyond the first failure line until a node is migrated.

### 0.2 Builder

New `tests/support/planner_payload.py` (module of test support, no source change). It builds on `declare_all_visual_carriers` (tests/support/model_ledger_fixtures.py:21) and replaces `ledger_fold_shapes.payload` for the same rows.

```python
class UnboundQuote(ValueError): ...   # raised when a quote is not an exact NFC, unambiguous substring of its segment

def model_item(prompt: str | PromptEnvelope, excerpt: str, kind: str, *, segment: int = 0,
               change_kind: str | None = None, requested_edit: bool = False,
               depends_on: Sequence[int] | None = None, covered_by: Sequence[int] | None = None,
               atomic: bool | None = True, **declared: Any) -> dict[str, Any]
def model_payload(prompt: str | PromptEnvelope, items: Sequence[Mapping[str, Any]], *,
                  coverage_complete: bool | None = True, non_visual: Sequence[Mapping[str, Any]] = (),
                  uncovered_ok: bool = False) -> dict[str, Any]      # wire dict, validates with RequirementPlannerPayload
def model_ledger(prompt, items, *, edit_instruction=False, **overrides) -> RequirementLedger
```

What it derives from the prompt: it builds the envelope the application builds, takes the application's own segments (`planner_segments`) and, per item with `atomic=True`, requires `excerpt_occurrences(raw, segment, excerpt)` to return exactly one span and `unicodedata.normalize("NFC", excerpt) == excerpt` (same functions the ledger uses, requirement_ledger.py:1587-1598). Otherwise it raises `UnboundQuote`; it never emits `atomic: true` for a quote that is not exactly in the prompt. Other fields it fills: `contract_version "3"`, `coverage_complete true`, `depends_on []` for a dependent kind when the test gave none (an explicit "no entity participant", the convention of `annotated_model_ledger`), `covered_by` for a flagged event via `declare_all_visual_carriers`, and a coverage check that every segment holds an atomic item or a `non_visual` row (else `UnboundQuote` unless `uncovered_ok=True`, which a refusal test names). `atomic=False/None` and `coverage_complete=None/False` are allowed (refusal tests); only `atomic=True` is checked for the quote. It reads no prose and picks no kind: kind, excerpt and change kind come from the test author.

Per family, the local helper (`build`, `ledger`, `payload`, `body`, `item`, `reply`) keeps its signature and routes through the builder, so most of the 317 nodes need no change in the test bodies.

### 0.3 Refusal test per family (kept or added)

No existing assert of a refusal is weakened. Existing A2 refusal tests are elsewhere (`test_planner_contract_v3.py:243,259,267,811-863`, `test_planner_attempt_detail.py:243`, `test_planner_attribution_precedence.py:274`) and stay untouched. I will add, in each family file group, one test that runs that family's own helper with `atomic=False` (or an unbound quote, `uncovered_ok`) and asserts `status is NEEDS_REVIEW` with `planner_segment_not_atomic` (or `planner_binding_unbound` / `planner_segment_uncovered`). Planned: removal_change_kinds (covers removal_requested_edit through the shared `build`), change_kind_plan, text_binding (covers text_expectations and text_e2d_review), merged_vlm_repair_edit_flag (covers planner_v7_interactions and planner_attempt_detail_merged), planner_obs_text_paths, claude_ledger_recheck, observation_audit (covers observation_not_applicable), correction_gate, reviewed_placement_planning, edit_rewrite_gate; plus builder tests `tests/unit/test_planner_payload_builder.py` (refuses a non-NFC quote, an absent quote, an ambiguous quote, an uncovered segment; emits `atomic` only when bound). Exact file:line list is given in the final report.

### 0.4 Source change needed?

None found by reading or by the first failures. Items that will not pass by test migration alone (reported, not papered over): test_requirement_reconciliation (v1 schema), test_planner_flag_replay (prompt text), test_reviewed_authorizations (digest, C11), test_generation_correction_adapter (negation scope), possibly test_correction_gate / test_edit_rewrite_gate. If a family needs a source change I stop and report it as a product finding.

### 0.5 Class sweep (scope)

Grep targets: `contract_version`, `RequirementPlannerPayload.model_validate`, `requirement_planner` payload dicts, `"atomic"`, `_max_atomic_excerpt_units`, `max_atomic_excerpt_units` over `tests/`. First count (measured, `grep -rl` over `tests/*.py`): 111 files mention `contract_version`; 67 of them on a line with a `"2"`/`"3"` literal; 20 of them with `"2"`; `max_atomic_excerpt` appears in 14 files of `tests/` and `src/` together (several are config fixtures that must keep the refused key). The table with file:line and migrated/already current/out of scope is produced during implementation.

### 0.6 Unknowns / questions (max 5, ranked)

1. The 21-file run covers 317 nodes; the CI triage names about 300 and "others 1-2 each" without file names. I took the named families plus the other A2-looking files from the same CI log. Is the run set right? (I will not touch the 12 C10 items.)
2. Tests that intentionally use an unbound or translated text item (test_text_binding pre-mortem 9, test_planner_obs_text_paths) need an item that is not exactly in the prompt. My plan: they keep that item as a plain dict (not via `model_item(atomic=True)`) and add atomic items around it, as the model would. OK?
3. For `depends_on` the builder defaults to `[]` ("declares no participant") when a test gave none. Tests that assert dependency edges must pass `depends_on` themselves. OK?

Plan (checkable finish line): per-family failing count 317 -> only the nodes listed in 0.4 as second cause; each of those reported with its cause; builder tests + 3-10 mutants killed; Ruff and flake8 clean on changed files; scratch removed. Estimated 90 tool calls for implementation.

## Progress log (Step 0 approved; QA answers: no `depends_on` default, quote checks, V2 untouched)

Builder: `tests/support/planner_payload.py` written (model_item, model_non_visual, model_payload, model_ledger, require_bound_quote, require_authored; `MISSING` sentinel; raises `PlannerFixtureError`/`UnboundQuote`). It never defaults `depends_on`/`covered_by`; coverage_complete=True is checked; version always "3". Builder tests (`tests/unit/test_planner_payload_builder.py`), mutants, refusal tests, sweep table: NOT YET WRITTEN.

Migrated and measured (focused run, same flags as Step 0):

| file | before | after | note |
|---|---|---|---|
| test_removal_change_kinds | 22 failed | 22 passed | local `build` -> builder; Item gets optional 4th element `depends_on`; every dependent row states `(0,)` |
| test_removal_requested_edit | 60 failed | 79 passed (with change_kinds: 101 passed) | edges `(0,)`; 4_4 now asserts `binding_duplicate_conflict` (old `change_kind_conflict` is no longer emitted by the binder since cbebd5be; refusal kept and strengthened to `status needs_review and requirements == ()`); 4_1 wire pin `v7` -> `v13` (cbebd5be moved v7 to v13) |
| test_change_kind_plan | 31 failed | 47 passed | `ledger()` via builder; `change_kind_conflict` tests -> `binding_duplicate_conflict` (v3 payload); NFD test renamed `..._binds_the_same_span` (decision 631 / option A, cf. test_planner_contract_v3.py:497) + new refusal `test_an_excerpt_that_is_not_the_same_nfc_text_binds_no_tag` (case, space, accent folding) |
| test_merged_vlm_repair_edit_flag | 16 failed | passed | `NO_ENTITY=()` on bare-phrase negatives, `reply()` verifies each item with `require_authored`; comment updated to `binding_duplicate_conflict` |
| test_planner_v7_interactions | 15 failed | 14 passed, 1 failed | failing: `test_the_one_v17_prompt_carries_both_instructions_in_the_agreed_order` = prompt text pin (`text.index(...)` ValueError; revision pin `REQUIREMENT_LEDGER_V22`), second cause, report only |
| test_planner_attempt_detail_merged | 2 failed | 2 passed | `with_verdicts` lacked `coverage_complete` and used quote "hat" not in the prompt "a red cat" -> `CAT_CONFLICT` on "cat" |

**Product finding (no source change allowed, so not fixed on the test side):** `_text_unbound` (requirement_ledger.py:1900) has no caller since cbebd5be (`git show cbebd5be` removes 5 call sites; `git grep -n "_text_unbound(" HEAD -- src` shows only the def). So the binder no longer emits `text_unbound`, `RequirementLedger.unbound_text_items` is always 0 from a planner reply, and every test asserting `unbound_text_items == 1` / `text_unbound` / `text_planner_unbound` / a repair carrying the unbound count (test_text_binding, test_text_expectations, test_text_e2d_review, test_planner_obs_text_paths) asserts a behaviour A2 removed. Those nodes are second causes; listed per node once migrated. PM decision needed: restore the emitter (source) or retire those asserts.
Other second causes so far: test_planner_v7_interactions prompt-text pin (1 node), test_planner_flag_replay (prompt text), test_requirement_reconciliation (v1 schema), test_reviewed_authorizations (C11 digest), test_generation_correction_adapter (negation scope).

Files changed so far (uncommitted): tests/support/planner_payload.py (new), tests/unit/test_removal_change_kinds.py, test_removal_requested_edit.py, test_change_kind_plan.py, test_merged_vlm_repair_edit_flag.py, test_planner_v7_interactions.py, test_planner_attempt_detail_merged.py. Scratch: `.tmp/c09fix/` (scripts `mig_*.py`; runner `sh .tmp/c09fix/pt.sh <out.txt> <pytest args>`).

Remaining: text_binding, text_expectations, text_e2d_review, planner_obs_text_paths, claude_ledger_recheck, correction_gate, edit_rewrite_gate, observation_not_applicable, observation_audit, reviewed_placement_planning, requirement_runtime (drop 2 dead asserts), report-only rows; builder tests, refusal tests, mutants, sweep table, ruff/flake8, EOL check, cleanup.

## FINAL STATE (stopped at the 130-call limit; ~135 used; NOT complete)

One run, 21 family files + builder tests, same flags: **317 failed / 483 passed -> 114 failed / 719 passed** (the 30 builder tests are new passes).

| file | before | after |
|---|---|---|
| removal_requested_edit / removal_change_kinds / change_kind_plan / merged_vlm_repair_edit_flag / planner_attempt_detail_merged | 60 / 22 / 31 / 16 / 2 | 0 each |
| requirement_runtime | 2 | 0 (dead `_max_atomic_excerpt_units` asserts dropped; key refusal stays at test_config.py:2473, test_a2_model_intent.py:761) |
| planner_v7_interactions | 15 | 1 (prompt-text pin, second cause) |
| text_e2d_review / text_binding / planner_obs_text_paths / text_expectations | 47 / 33 / 14 / 42 | 34 / 16 / 16 / 14 (see below) |
| claude_ledger_recheck, reviewed_placement_planning, edit_rewrite_gate, correction_gate, observation_not_applicable, observation_audit | 10, 5, 4, 4, 3, 2 | unchanged: NOT MIGRATED (out of budget) |
| generation_correction_adapter 2, reviewed_authorizations 1 (C11), requirement_reconciliation 1, planner_flag_replay 1 | | unchanged, report-only |

Text family: its remaining 80 nodes still carry the `text_unbound` / `unbound_text_items` / `text_planner_unbound` assertion (product finding above, no emitter since cbebd5be) or have not been inspected one by one: planner_obs_text_paths 16 (5 text_unbound, 1 unbound_text_items, 3 other), text_binding 16, text_e2d_review 34, text_expectations 14. Not all 80 are proven to be the removed emitter; `other` rows (e.g. `test_pre_mortem_23_...repair_cannot_add_a_text_carrier`, `test_pre_mortem_11_...text_tag_on_another_kind`, `test_r1_2_a_translated_text_on_any_kind_is_counted`) need a per-node look.

Changed asserts (old -> new): 4_4 `change_kind_conflict` -> `binding_duplicate_conflict`, final `status != complete or coverage_verdict != trusted` -> `status == needs_review and requirements == ()` (stronger); 4_1 `requirement-planner-wire-v7` -> `v13`; change_kind_plan duplicate tests `change_kind_conflict` -> `binding_duplicate_conflict`; NFD "binds no tag" -> "binds the same span" (decision 631 option A) with a new refusal for case/space/accent folding; requirement_runtime two `_max_atomic_excerpt_units` asserts removed. No other refusal assert was weakened.

Refusal tests (all in `tests/unit/test_planner_payload_builder.py`, ledger-side via `resolve_planner_payload`/`model_ledger`): non-atomic -> `segment_not_atomic`; unbound -> `binding_unbound`; ambiguous -> `binding_ambiguous`; dependent without `depends_on` -> `binding_unbound`; flagged event without `covered_by` -> `binding_unbound`; uncovered segment -> `segment_uncovered` + needs_review; v2 payload with v3 fields -> ValidationError. Per-family refusal tests inside the other family files: removal_change_kinds/removal_requested_edit keep their existing ones plus 4_4; change_kind_plan new NFC-fold refusal; the planned per-family additions for text_*, claude_ledger_recheck, observation_audit, correction_gate, reviewed_placement_planning, edit_rewrite_gate are NOT written.

Builder mutants (scratch copy via `.tmp/c09fix/mutate.py`): 10 run, first run 9 killed / 1 survived (non-atomic counted as covered); test `test_a_non_atomic_item_does_not_cover_its_segment` added; rerun: all 10 killed.

Lint on the 13 changed files: `ruff check` clean, `ruff format --check`: `13 files already formatted`, flake8 clean after two docstring/comment line shortenings, `eol_check.py` clean. Last focused run (builder + 5 migrated families + requirement_runtime): 225 passed.

Class sweep (partial, measured): 111 test files mention `contract_version`, 67 with a `"2"`/`"3"` literal on the same line, 20 with `"2"`; `max_atomic_excerpt` in 14 files of tests/ and src/. The per-helper table with file:line was NOT produced.

## PART 2 (worker s-c09b) - Step 0: text_unbound measurement and remaining-family plan

Status: Step 0 written; STOPPED for PM approval. No file outside this task file and `.tmp/c09b/` changed. HEAD `2dab4dfe`. Note: this task file has no "go answers" section (the brief says it does); I rely on the brief's text (no default `depends_on`/`covered_by`, v2-refusal tests stay, 4 report-only nodes) and ask in 3 below.

### P2.1 Measured baseline (one run, 21 family files + builder tests, `.tmp/c09b/base.txt`, via root `test_slot.py`, `-n 2`)

`114 failed, 719 passed in 36.76s` (same as part 1). Per file failing: planner_obs_text_paths 16, text_binding 16, text_e2d_review 34, text_expectations 14, claude_ledger_recheck 10, reviewed_placement_planning 5, edit_rewrite_gate 4, correction_gate 4, observation_not_applicable 3, observation_audit 2, generation_correction_adapter 2, planner_v7_interactions 1, planner_flag_replay 1, requirement_reconciliation 1, reviewed_authorizations 1.

### P2.2 text_unbound: product measurement (no source change)

Probe `.tmp/c09b/measure_text_unbound.py` (run via `.tmp/c09b/run_py.sh`; test helpers of `test_text_binding`; prompt `Sign reading "EXIT"`, items: entity "Sign" + one identity item with `change_kind "text"`):

| case | issue codes | status | coverage_verdict | diagnostics | unbound_text_items | requirements |
|---|---|---|---|---|---|---|
| A control, text "EXIT" bound | none | complete | trusted | none | 0 | 2 |
| B text "LOI RA" not in prompt, `atomic true` | `excerpt_not_found`, `binding_unbound` | needs_review | needs_review | `planner_binding_unbound` | 0 | 0 |
| C same, `atomic false` | `excerpt_not_found`, `binding_unbound` | needs_review | needs_review | `planner_binding_unbound` | 0 | 0 |
| D unbound text + a bound `attribute` item | `excerpt_not_found`, `binding_unbound` | needs_review | needs_review | `planner_binding_unbound` | 0 | 0 |

Old call sites (`git show cbebd5be -- src/image_correction/requirement_ledger.py`): `_text_unbound(...)` was appended (a) when `_locate` found no span for a text-tagged item (`if tagged:`), (b) when the pooled place of a repeated excerpt ran out (`binding_ambiguous` + text_unbound), (c) on an ambiguous endpoint, (d) on a duplicate with a different change kind (`change_kind_conflict`), (e) when an ambiguous `present` text was skipped (advisory, the other requirements kept their trust, `text_unbound` counted on the ledger). The commit replaced them with `binding_unbound` (not found) and `binding_ambiguous` (ambiguous) for every item, text or not, both in `BLOCKING_PLANNER_ISSUES` (`requirement_ledger.py:186-198`); any `binding_*` issue empties `requirements` (`:2163-2165`) and the status is `needs_review` (diagnostics non-empty, `:2418`).

Answer: **an unbound text item cannot reach COMPLETE** (cases B-D: needs_review, requirements 0). It ends stricter than before (old: ambiguous present-text kept the other requirements trusted and counted 1; now the whole reply is refused). What is lost: the counter `unbound_text_items` stays 0, the "a text was asked and could not be bound" repair carry (`carry_unbound_text`, `:1976-1987`; `TextBaseline.unbound` is always 0) and the repair-guidance text for `text_unbound` (`requirement_planner.py:2142`, now the generic `binding_unbound` line). Consumers at `:1964`, `:1985`, `:2182` and `requirement_planner.py:2142` are unreachable from a planner reply (the literal `"text_unbound"` stays in the issue-code list at `:181`). Source change is out of scope; they are a dead-code observation for the PM.

Consequence for tests: every test asserting `unbound_text_items == 1`, `"text_unbound" in codes`, `text_planner_unbound` or a repair carrying the count asserts a removed behaviour. Sweep counts (`grep -rn`, tests/): planner_obs_text_paths 22 lines, text_e2d_review 27, text_binding 15, text_expectations 2, test_reviewed_authorizations 1, `tests/support/bound_scope_inventory.json` 1 (a pinned inventory; to inspect, not edit blindly). My plan (no restore of the emitter, which would be a source change): convert each such assert to the A2 outcome of the same input (`binding_unbound`/`binding_ambiguous` in `codes`, `status needs_review`, `planner_binding_unbound` diagnostic, `requirements == ()`), keeping every refusal at least as strong; a test whose whole subject is the counter or the carry (e.g. `test_a_skipped_text_keeps_the_other_requirements_trusted_and_is_counted`, `test_the_ledger_dump_is_unchanged_while_nothing_is_unbound`) is rewritten to the new measured outcome or, if nothing of it survives, listed as retired with the reason; none is deleted silently.

### P2.3 Remaining-family plan (explicit edges, no defaults)

1. Text families (80 nodes: obs_text_paths 16, text_binding 16, e2d_review 34, expectations 14): first a per-node classification table (counter assert vs second cause vs plain fixture), then migrate the plain ones through `tests/support/planner_payload.py`, convert the counter asserts as in P2.2; items meant to be unbound stay plain dicts with `atomic` per what a model would send, never via `model_item(atomic=True)`.
2. claude_ledger_recheck (10), reviewed_placement_planning (5), edit_rewrite_gate (4), correction_gate (4), observation_not_applicable (3), observation_audit (2): hand-built payloads to `model_payload`/`model_item` with explicit `depends_on`/`covered_by`; correction_gate and edit_rewrite_gate have a possible second cause (reported, not papered over).
3. Report-only (not C09, listed per node): generation_correction_adapter 2 (negation scope), planner_v7_interactions 1 (prompt-text pin), planner_flag_replay 1 (prompt text), requirement_reconciliation 1 (v1 schema), reviewed_authorizations 1 (C11 digest). That is 6 nodes; the brief says 4 report-only nodes: I will report all 6 and ask which 4 you meant.
4. Per-family refusal tests added: one test per migrated family file running its helper with `atomic=False` or an unbound quote and asserting `needs_review` plus the planner code; file:line list in the final report. V2-refusal tests (`test_planner_contract_v3.py`, builder test v2 payload) stay untouched.
5. Sweep table: every hand-built planner payload left, per file:line (grep `contract_version`, `"requirements":`, `RequirementPlannerPayload.model_validate`), labelled migrated / already current / out of scope.

### P2.4 Questions (ranked)

1. Approve converting `text_unbound`/`unbound_text_items` asserts to the A2 outcome (P2.2) instead of restoring the emitter? Dead consumers stay for the PM.
2. Which 4 nodes are report-only (I count 6, P2.3 item 3)?
3. May I read `tests/support/bound_scope_inventory.json` and update its `text_unbound` entry if a test pins it (test-support file, not source)?

### P2.5 Go answers (PM, Step 0 accepted)

1. Yes: convert each `text_unbound` / `unbound_text_items` / `text_planner_unbound` assert to the outcome the same input produces now (cite the probe `.tmp/c09b/measure_text_unbound.py`, output in P2.2, in the changed-assert table). No source change. Dead consumers (`requirement_ledger.py:1964`, `:1985`, `:2182`, `requirement_planner.py:2142`, `carry_unbound_text`) are a separate PM product item: list with file:line, do not edit.
2. Report-only nodes are 6 (generation_correction_adapter x2, planner_v7_interactions 1 prompt pin, planner_flag_replay 1, requirement_reconciliation 1, reviewed_authorizations 1 C11): one line each (node id, measured cause, owning cluster); not edited.
3. May read `tests/support/bound_scope_inventory.json`; update its `text_unbound` entry only if a test pins it and the change follows the measured behaviour (quote old/new entry and pinning test file:line).
Budget: about 90 tool calls, past 120 stop. Git forbidden; change left uncommitted.

### P2.6 Progress (implementation, ~75 tool calls used since the go; scratch `.tmp/c09b/`: `pt.sh <out> <pytest args>`, `run_py.sh <script>`, `families.sh <out>`, edit scripts `edit_*.py`, probes `measure_text_unbound.py`, `probe_tb.py`, `probe_r11.py`)

Done (focused runs, same flags): test_planner_obs_text_paths 16 -> 0 (27 passed); test_text_binding 16 -> 0; test_text_e2d_review 34 -> 0 (80 passed, 4 strict xfail, see finding F1); test_text_expectations 14 -> 0 (67 passed); test_claude_ledger_recheck 10 -> 0 (22 passed, +1 refusal test). `bound_scope_inventory.json`: its only hit is `RequirementLedger::unbound_text_items::default=0` (a source default, no test pins behaviour): NOT edited.
Remaining (18 failing, measured first lines): reviewed_placement_planning 5, edit_rewrite_gate 4, correction_gate 4, observation_not_applicable 3, observation_audit 2 (+ 6 report-only nodes).

Changed asserts (old -> new, all measured; probe = `.tmp/c09b/measure_text_unbound.py` unless stated):
- obs_text_paths: `text_unbound` rows -> `binding_ambiguous`/`binding_unbound` blocking rows; "skipped text keeps others trusted and counted" -> whole reply `needs_review`, requirements `()`, unbound 0, diag `planner_binding_ambiguous`; relocation test -> "contained text is ambiguous, never relocated" (A2 infers nothing from containment); credited spans `[(a,b),(c,d)]` -> `()` (no span credited); repair test fixture: first reply = head + unbound text (conflict items dropped from it; they would now be bound obligations).
- text_binding: pre-mortem 9 (6 params), flagged negative, dump, segment tests: `unbound_text_items == 1` -> `needs_review` + `planner_binding_unbound` + requirements `()`; pre-mortem 1 (NFD prompt, NFC quote): `unbound == 1` -> binds, trusted (decision 631; probe_tb.py); repair tests: first reply made untrusted by `coverage_complete false` (`reply_json(..., complete=False)`) instead of `DOOR_CONFLICT` (removed).
- text_e2d_review: R1-2 "counted" -> refused; R1-3 ambiguous-present "distrusts only text" -> whole reply refused; "no exact-case match -> quoted occurrence" -> case-differing quote refused, exact quote binds (decision 631); fix3 entity-in-identity: `binding_entity_in_identity` has NO emitter (only list mentions at requirement_ledger.py:179,195), the unique sibling now binds (`codes == []`); merged R1-1 tests need `authored=False`; R1-1 "drops an unbound text": 4 nodes strict xfail (F1).
- text_expectations: case-folded quote refused (`planner_unavailable`); pre-mortem 9 `problems(text_planner_unbound)` -> `planner_unavailable`/untrusted; pre-mortem 13 (new contains old, 4 nodes): old text also occurs inside the new one so no unique exact quote -> refused `planner_unavailable`, judge assertions kept on direct `TextExpectation`s (F3); pre-mortem 6 (OPEN inside REOPENED): `planner_unavailable` -> `expectations` present `OPEN` (word-boundary veto removed by eba0ce82, F4); first-problem-stable test uses a request text for the 2nd problem.
- claude_ledger_recheck: "uncovered words" ledger untrusted -> model states `coverage_complete false` (`incomplete_reply`); new refusal test non-atomic item keeps the local refusal.

Product findings (PM, no source change): F1 (new, probe_r11.py): a repair that drops the first reply's unbound text ends `complete`/`trusted`, `unbound_text_items 0`, text plan `none` (both planner provider routes and both merged runners): the "carry the unbound count" guard is dead; the 4 old-safe asserts are kept as strict xfail (`test_text_e2d_review.py`, marker `DROPPED_UNBOUND_TEXT`). F2: dead consumers of `text_unbound`: requirement_ledger.py:181 (code literal), :1900 (`_text_unbound`), :1964 (`TextBaseline` count), :1976-1987 (`carry_unbound_text`), :2182 (`unbound_text_items=sum(...)`), requirement_planner.py:2142 (repair guidance), :1743 (call), text_expectations.py:53 (`TEXT_PLANNER_UNBOUND`); plus `binding_entity_in_identity` (requirement_ledger.py:179,195; test_planner_attribution_provider_labels.py:555) has no emitter. F3: a replacement whose new text contains the old one ("OPEN" -> "OPEN NOW") cannot be quoted uniquely under exact binding: the reply is refused (fail-closed but a common edit stays `needs_review`). F4: a quote inside a longer word binds and becomes an expectation (decision 533 veto removed by eba0ce82).

Plan finish line: 114 -> only the report-only nodes; per-family before/after quoted; refusal tests listed; Ruff, ruff format, flake8 clean on changed files; scratch `.tmp/c09b/` removed at the end (the untracked `tests/unit/test_zz_measure_659.py` stays).

### P2.7 Result (final run `.tmp/c09b/families.sh`, same flags: 6 failed, 828 passed, 4 xfailed; before 114 failed, 719 passed)

Per-family failing before -> after: claude_ledger_recheck 10->0, correction_gate 4->0, edit_rewrite_gate 4->0, observation_audit 2->0, observation_not_applicable 3->0, planner_obs_text_paths 16->0, reviewed_placement_planning 5->0, text_binding 16->0, text_e2d_review 34->0 (4 strict xfail, F1), text_expectations 14->0, report-only 6->6 (not edited).

Changed asserts, last three families (probes `.tmp/c09b/probe_rg.py`, `probe_sl.py`, `probe_na.py`):
- reviewed_placement_planning: "unbound target label spends no placement call" -> a label naming no ledger entity ("dog") no longer gates the call (the group comes from the ledger structure): 3 calls, then `AuditExecutionError` "did not produce a validated plan" (new test :96); refused-eligibility test keeps `unconfigured` / `unverifiable`; g5 forged-empty-forbidden-indices -> the text rescan is gone (decision 576): `decision.code is None`, and the model's `forbidden_conflict="n0"` flag on the intact group still rejects (:203).
- edit_rewrite_gate (second cause, F5): `planner_segments` drops declared kinds since cbebd5be (`requirement_ledger.py:1454`), so `build_structured_requirement_ledger` of any tag prompt is `needs_review` with no requirement (probe_sl.py). Result: only a byte-identical rewrite binds; "dog" now `candidate_ledger_structured_incomplete` (was `candidate_requirements_differ`); the tag-block reply ends the gate `needs_review` with `merged_vlm_unavailable:prompt_invalid`, no bundle (was a bundle with `not_produced`); property example `"  entity:cat\t"` is refused, the bound example is `ORIGINAL`.
- correction_gate: stale hand-built ledgers (structured builder, no `depends_on`) -> `model_ledger`/`model_payload` with explicit `depends_on=[]` through two local helpers (`_tag_prompt`, `_model_read_ledger`).
- observation_audit / not_applicable: builder ledgers; `remove_count` is dropped from stored proposals when not offered (`_offered_keys`).

Refusal tests per family (file:line): obs_text_paths `test_planner_obs_text_paths.py:167,188`; text_binding `:163,194`; text_e2d_review `:132,142`; text_expectations `:136,207`; claude_ledger_recheck `:230` (new); observation_audit `:492` (new); observation_not_applicable `:210` (new); reviewed_placement_planning `:96` (new), `:203`; edit_rewrite_gate `:375` (new); correction_gate `:431` (new). A2 refusal asserts were converted only to the outcome of the same input, never weakened; the v2-refusal tests are untouched.

New product findings (PM, no source change): F5 structured admission of an edit rewrite is dead for any candidate other than the original bytes (`prompt_enhancement.py:585-615`, `ledger_equivalence_verified` unreachable for tags); F6 the placement "target label" and the "text rescan of forbidden negatives" defences are gone (decision 576 consequence, not a defect); F7 a merged reply with an unsafe prompt fails the whole merged call and, with no structured fallback for tag prompts, the gate ends `needs_review` with no bundle.

Report-only nodes (6, not edited; measured first cause from the final run):
- `test_generation_correction_adapter.py::test_spy01_spy02_spy03_correction_never_plans_retrieves_or_downloads`: bundle digest is None because auto-reference evidence reasons `auto_reference_negation_scope_unproven` (A1/A2 negation scope); owner: A1 auto-reference cluster.
- `test_generation_correction_adapter.py::test_exp01_an_expired_bundle_is_text_only_capped_and_not_retrieved`: expected `frozen_bundle_expired`, got `negation_scope_unproven`; same cause and owner.
- `test_planner_v7_interactions.py::test_the_one_v17_prompt_carries_both_instructions_in_the_agreed_order`: `substring not found`, a pinned instruction text absent from planner prompt V27; owner: planner prompt pin cluster.
- `test_planner_flag_replay.py::test_the_planner_text_puts_the_flag_on_the_negative_and_the_command_event`: pinned phrase "on its negative item and on the event that is the order itself" absent from the V27 prompt; same owner.
- `test_requirement_reconciliation.py::test_upgraded_ledger_stays_at_review_even_with_new_hash_observations`: `RequirementLedger` validation "v1 ledger contains fields outside the v1 schema" (upgraded-ledger fixture carries new fields); owner: reconciliation/ledger-schema cluster.
- `test_reviewed_authorizations.py::test_v2_authorization_exact_bytes_with_empty_a3_route_attempt_fields`: exact canonical bytes differ at index 947 (`8` vs `7`); owner: C11.

Class sweep: asserts on `text_unbound` / `unbound_text_items` / `text_planner_unbound` after this change (all converted unless noted): `test_planner_obs_text_paths.py` 10-14,118-124 (code-set membership kept), 156-197,222,234,313-315,477; `test_text_binding.py` 10-11,176-269,315,325; `test_text_e2d_review.py` 10-12,110-137,168-273,319-389,445-489 (126, 128, 185, 186 are the 4 strict xfail, old-safe expectation kept); `test_text_expectations.py` 210-211; `test_reviewed_authorizations.py:315` (a v2 key list, report-only C11, untouched); `bound_scope_inventory.json:248` (source default, not a test pin, not edited).
Hand-built planner payloads (`"contract_version": "3"`, `RequirementPlannerPayload.model_validate`, `"requirements": [`): migrated here: `test_correction_gate.py:139`, `test_observation_audit.py:71-76`, `test_planner_obs_text_paths.py:97,99`, `test_text_binding.py:106,116`, `test_text_expectations.py:180,368`, `test_merged_vlm_gate_wiring.py:80` (unchanged, passes). Every other hit (about 100 files from `tests/integration/test_qwen_audit_service.py:86` to `tests/unit/test_wp9_diagnostic_script.py:71`, builders `tests/support/planner_payload.py:222,242`, `tests/support/model_ledger_fixtures.py:66,68`, `tests/support/merged_vlm_double.py:105,155`) is labelled "already current by outcome": none of those files was in the 114 failing nodes, and I did not read each payload; the Ubuntu CI is the canonical evidence. Out of scope: the 6 report-only nodes above.

Lint: `ruff check` "All checks passed!", `ruff format --check` "11 files already formatted", flake8 (project config) no output, `eol_check` clean, on the 11 changed test files. The task file and PM-owned files are untouched except this section.

## C09 TRACE

### Step 0 (R-261)

- Unknowns: whether A1/A2 explicitly removed each guard, whether surviving typed checks cover the same inputs, and whether historical parent snapshots are available within the Git ban. A refusal from a different gate can hide the actual result.
- Ranked questions: (1) Which prior refusals express current policy? Compare the approved task steps, cited decisions and red-proof tests. (2) Which outcomes need execution to distinguish causes? Probe each ambiguous path with isolated doubles and explicit outcomes. (3) Can exact parent lines be sourced offline without Git? Search the task records and local evidence, and label unavailable lines rather than infer them.
- Items: product F1 dropped unbound text, F2 dead consumers, F3 nested replacement literals, F4 mid-word quote, F5 rewrite equivalence, F6 placement labels and negative rescans, F7 unsafe merged rewrite. Review items: dropped repair, mid-word quote, entity-in-identity, forged empty negatives, NFC refusal reason, placement retry refusal reason.
- Plan: read A1/A2 task steps and named tests, decisions 589 and 628–631 and their cited records, current callers and the six-item review. Produce 13 classifications, sweep affected siblings, provide two causal refusal assertions, verify the report-only change and remove scratch.

### Classification (R-261)

Historical attribution uses the supplied mapping `eba0ce82` (A1), `cbebd5be` (A2) and the introducing task records. Current test lines are from the observed worktree. Gemini's original locations are indexed in `.tmp/c09rev-1-gemini.md:16–45`. Exact parent source lines are **unverified** where cited below. No Git command ran. The PM can check the two named parent revisions against the cited historical contracts and guard symbols before assigning fixes.

Decisions 589, 628–631, 648 and 657 are at `tasks/DECISIONS_INDEX.md:198,155–158,174,183`. The full 630 rule says the configured model reads intent and “if it cannot, the job ends unverified/review.” The full 631 rule says a model quote binds “only by exact text after Unicode NFC.” Decision 589 requires “two readers, machine checks; mismatch -> review.” An `expectations` plan, a placement decision with no code and a trusted planner ledger are intermediate results. No final image was generated, edited or judged. [Full decisions 628–631](archive/DECISIONS_INDEX-condensed-rows-20261121.md#L33)

| ID | Class | Evidence and introducing tests | Observed (scripted CPU doubles) | Proposed handling |
|---|---|---|---|---|
| F1 | regression | A2 Step 5 says “fixed lossy repair preservation” (`R3_AUDIT_FIX_A2_TASK.md:169–170`). Decision 630 and the explicit E2d rule “A repair that leaves out an unbound text still reads unverified” (`contracts/REQUIREMENT_PLANNER.md:179)) both apply. A2's `test_a2_repair_bindings.py:16–38` exercises already-bound spans and entities. The former guard was the resolver's `_text_unbound` emission feeding `text_baseline`. Historical emission cases are recorded at contract :177–178. Exact `cbebd5be^` emission lines are unverified. In current `requirement_ledger.py:1586–1598,1964` the resolver emits generic issues and the baseline counts only the retired emission. | 4/4 paths (Claude/Qwen planner and per-request/arm merged) ended `complete / trusted`, unbound count 0, text plan `none`. Both merged paths made two scripted calls. | Keep the four strict xfails and open one product fix. Bind first-reply failure to the model item's explicit text tag and item-indexed binding evidence at the shared baseline. Preserve an unverified text outcome or refuse the repaired ledger on both routes. |
| F2 | regression | The `text_unbound` producer is gone, undercutting A2's repair-preservation Step 5, decision 630 and contract :179. `_text_unbound` has only its definition (`requirement_ledger.py:1900`). Its historical emitter and unlocated-item trace are documented at contract :177–178. Current downstream lines are `requirement_ledger.py:1964,1976–1987,2182`, `requirement_planner.py:1743,2142`, `merged_vlm_service.py:1458` and `text_expectations.py:138–139`. A2's repair red-proof tests at `test_a2_repair_bindings.py:16–38` do not exercise that emitter. The separate `binding_entity_in_identity` emission was deliberately removed (G3). Its closed code and historical attribution reader survive (`requirement_ledger.py:179,195`, `requirement_planner.py:2106`, `test_planner_attribution_provider_labels.py:555`). | Same four F1 observations. The carry has callers on both paths. Its input count is 0. | Fix with F1. Keep historical diagnostic decoding and attribution. Retire unreachable live-only branches only after the safe replacement has regression coverage. |
| F3 | deliberate | A2 Step 5 removed “dead ambiguous-quote heuristics” and the sweep says “no … ambiguous-quote fallback” (`R3_AUDIT_FIX_A2_TASK.md:169–170,187–188`). Decision 631 plus the A1 invariant “Repeated quotes must not acquire invented entity identity” (`R3_AUDIT_FIX_A1_TASK.md:22`) support this refusal. `test_a2_quote_offsets.py:41–53` enumerates all exact occurrences. Decision 515 still requires new text present and old text absent (`tasks/archive/DECISIONS_INDEX-condensed-rows-20261031.md:11`). | For `OPEN` → `OPEN NOW`, ledger `needs_review` with `planner_binding_ambiguous`. Text plan `planner_unavailable`, 0 expectations. Current test :315–337 covers both directions and the independent OCR comparison. | Keep the refusal and judge assertions with citations. A supported nested replacement needs uniquely bound, model-declared source evidence for both sides. |
| F4 | deliberate | A2 specifies “no word-edge or proximity veto” and replaces “whole-word test oracles with explicit model declarations” (`R3_AUDIT_FIX_A2_TASK.md:46,165–167,188`). A1 keeps “Quote occurrence and obligation identity … NFC only” (`R3_AUDIT_FIX_A1_TASK.md:48,210`). The A1 and A2 tests are `test_audit_a1_intent.py:124–135` and `test_a2_quote_offsets.py:41–53`. Decision 631 supersedes the word-edge rule recorded in `R3_PLANNER_WF_FIX_TASK.md:94,193` (533 commissioned workflow analysis, 535 approved its fix). | Unique `OPEN` inside `REOPENED` yielded a complete ledger and one present expectation. `text_expectations.py:152–159` still checks raw slice and carrier-text identity. | Keep `test_text_expectations.py:225–236` with decision 631. Correct the stale comments at :239–256. That forged fixture changes the source excerpt while retaining the old carrier text, so the refusal tests the surviving identity check. |
| F5 | unclear | A2 Step 2 says “coverage_complete/atomic/depends_on/covered_by evidence controls trust” (`R3_AUDIT_FIX_A2_TASK.md:163–164`). Decision 630 and decision 247 support requiring model-declared intent for original tags. A1 Step 13 forwards these declarations (`R3_AUDIT_FIX_A1_TASK.md:400`). `test_a2_model_intent.py:36–50,652–703` and `test_audit_a1_round3.py:186–238` cover full source and declaration admission. Earlier M3c explicitly accepted reordered tags under the structured check, zero calls (`R3_MERGED_VLM_TASK.md:1175,1240,1332`). A2 does not record whether that distinct candidate capability should be retired or reimplemented using existing model evidence. | Original candidate bound by `preservation_proven`. Whitespace-only variant and `entity:dog` both returned `candidate_ledger_structured_incomplete`, with the original review bundle intact. `requirement_ledger.py:1451–1468` strips all declared kinds before the builder inspects them, so `prompt_enhancement.py:614–620` cannot reach equivalence on a changed candidate. | Keep the refusal tests. Ask the owning product task to resolve the supersession and make the chosen contract and tests explicit. `structured_then_vlm` remains a separately configured branch at `merged_vlm_edit.py:400–429`. |
| F6 | deliberate | A2 Steps 1 and 3 remove “substring/synonym and anchor spelling intent readers” and move authority to exact NFC model evidence (`R3_AUDIT_FIX_A2_TASK.md:161–166,185`). Decisions 629–631 and 282(g) put negation meaning with the model. `test_a2_model_intent.py:398–417,445–478` covers car/carpet, model target shape and checked anchor IDs. Former placement intent rules are described at `R2_C2_MISSING_OBJECT_PLACEMENT_TASK.md:310`. | Ledger index 2 with model label `dog` got to placement. Given a matching scripted reply, it produced a review-only proposal. A model conflict for intact negative index 3 refused. | Keep ID/schema and explicit-conflict tests with citations. Track typed context truncation separately under G4. |
| F7 | deliberate | A2 Step 2 requires explicit model coverage (`R3_AUDIT_FIX_A2_TASK.md:163–164`). A1 Step 13 retains full prompt and coverage projection (`R3_AUDIT_FIX_A1_TASK.md:400`). The M3b task records “A tag-character reply is refused earlier by the merged service” (`R3_MERGED_VLM_TASK.md:1041,1050`). `test_audit_a1_round3.py:231–235` refuses missing model coverage. Decision 630 sends a job to review when required intent evidence is unavailable. | U+E0041 candidate yielded `needs_review`, `planner_incomplete` and `merged_vlm_unavailable:prompt_invalid`, with no rewrite evidence or bundle. `merged_vlm_contract.py:844–851` refuses the reply, `merged_vlm_service.py:815–821` requires a model plan and `correction_gate.py:652–679` refuses the resulting untrusted ledger. | Keep the closed refusal in `test_edit_rewrite_gate.py:348–359`. The M3 fallback at task :641 covers a separately rejected candidate with an already validated plan and verdicts. |
| G1 · P0 dropped repair | regression | Gemini :16–20. Same producer loss and intended hold as F1. Current strict-xfail nodes are `test_text_e2d_review.py:113–128,176–186`. A2 Step 5's named repair tests stop at bound obligations. | Same 4/4 as F1. The siblings retaining the invalid item still assert `binding_unbound` at :132–149,190–202. | Keep the four strict xfails. Fix and re-enable them together. Update the comments claiming the carry itself has no caller. |
| G2 · P1 mid-word quote | deliberate | Gemini :22–25. Same A1 :48 and A2 :46,165–167 evidence, decision 631 and A2 exact-subquote property as F4. | One present expectation for the exact unique `OPEN` quote, with zero planning problems. | Keep the exact model-quote assertion. Preserve source/excerpt mismatch refusal and distinguish planning expectations from the OCR verdict. |
| G3 · P1 entity inside identity | deliberate | Gemini :27–30. A2 Step 4 “replaced width/fan-out/identity/whole-word test oracles with explicit model declarations” (`R3_AUDIT_FIX_A2_TASK.md:167`). A2 Step 3 removed overlap attribution and :42 forbids intent overrides from overlap. Decision 630 controls semantics. `test_a2_model_intent.py:166–219,326–354` exercises declared IDs and authority under overlap. The former containment veto is explicitly documented at `contracts/REQUIREMENT_PLANNER.md:102,115`. | Unique `Cafe` entity inside the `Cafe Roma` identity yielded `complete / trusted`, 4 bound requirements and no issues. The repeated identity sibling at `test_text_e2d_review.py:503–511` still requires `binding_ambiguous`. | Keep unique and ambiguous cases with citations. Replace the obsolete comment that the sibling still exercises the old containment veto. |
| G4 · P1 forged forbidden indices | regression | Gemini :32–35. The lexical rescan was deliberately removed (F6), while A2 Step 1 retained “transport/schema/arithmetic checks” (:161–162) and :42 requires source-bound structure. The previous revalidation contract explicitly tested forged empty indices (`R2_F4_REVIEWED_PLACEMENT_TASK.md:154`). Exact `cbebd5be^` `observation_audit.py` negative-rescan line is unverified. Today the builder derives every typed negative at :1860–1864, but :2557–2563 rebinds target and anchor only and :2640 checks only the reply flag. A2's car/carpet test at :398 exercises lexical independence, not forged context. | Identical ledger and clean reply: intact indices `(3,)` and forged `()` both returned code `None`. Intact index with model flag 3 returned `placement_conflicts_with_negation`. The spoof used an in-memory group copy. Normal group construction populated index 3. | Strict xfail the intended rejection of dropped typed context, with an unchanged ledger and a clean-reply control. Open a product fix that checks the full typed index set against the ledger before schema/render and validation. Preserve the explicit-conflict test. |
| G5 · P2 NFC test reason | deliberate | Gemini :37–40 describes an older assertion. A2 Step 3 moved to “exact NFC” (`R3_AUDIT_FIX_A2_TASK.md:165`), decision 631. A2's refusal/property nodes are `test_a2_model_intent.py:629–638` and `test_a2_quote_offsets.py:27,41,56`. The current `test_change_kind_plan.py:207–219` already checks `excerpt_not_found`. `requirement_ledger.py:1586–1608,1730–1735` resolves the quote before consulting atomicity. | Both folded spellings are unbound with both values of atomicity. Exact `đổi nền` binds with both, and only the non-atomic exact input reports `segment_not_atomic`. | Set `atomic=True`, supply a complete hostile v3 wire reply and use the exact item-indexed assertion below. Keep an exact-spelling positive control. |
| G6 · P2 placement test reason | deliberate | Gemini :42–45. A2 Step 1 and :185 remove spelling admission under 630, with checked model labels and IDs (`test_a2_model_intent.py:398–417,445–478`). The historical pre-call target matcher is documented at `R2_C2_MISSING_OBJECT_PLACEMENT_TASK.md:310`. Live code requires valid label transport and in-range structured indices at `observation_audit.py:1689–1701`. Current `test_reviewed_placement_planning.py:96–108` supplies only the two pre-placement replies and observes the generic audit failure on call 3. | No third reply: 3 calls and generic `AuditExecutionError`. Matching third reply: 3 calls and proposal present. Explicit conflict: 3 calls, no proposal and `placement_conflicts_with_negation`. Unconfigured placement: 2 calls, no proposal and `placement_not_configured`. Empty and out-of-range indices directly returned `placement_target_unbound`. | Replace the retry-based oracle using the exact causal assertions below. The model-authored label alone has no expected refusal. |

### Causal assertions for the two P2 items

- **G5:** create `RequirementPlannerPayload` from explicit v3 wire data with `coverage_complete=True` and `atomic=True`, bypassing only the fixture builder's preflight, which rejects deliberately unbound inputs. After `resolve_planner_payload`, assert `assert [(issue.item, issue.code) for issue in issues if issue.item == 0] == [(0, "excerpt_not_found"), (0, "binding_unbound")]` and `assert not any(item.provider_authored for item in bound)`. An exact-spelling control must yield one provider-authored item and zero issues.
- **G6:** supply a third schema-valid scripted reply with `object="dog"` and `forbidden_conflict="n0"`, then assert `assert execution.review_reason_codes == (PlacementCode.CONFLICTS_WITH_NEGATION.value,)`, `assert execution.placement_proposal is None` and `assert len(transport.calls) == 3`. A matching clear reply is the label-acceptance control. For the pre-dispatch structural case use `assert _bind_group(ledger, (), group.target) is PlacementCode.TARGET_UNBOUND` plus the out-of-range variant. A separate unconfigured service case can require `assert execution.review_reason_codes == (PlacementCode.NOT_CONFIGURED.value,)` with two calls.

### Regression class sweep

- **F1/F2/G1 · repair loses unresolved model evidence.** In `requirement_ledger.py:1586–1598,1649–1662,1689–1699`, missing quote/wrong segment, repeated exact quote, missing bound dependency/carrier and duplicate declaration conflict use generic issues. The old documented text accounting at contract :177–178 covered ambiguity, wrong segment, no occurrence and conflicting duplicates. Sweep its present/absent carriers using explicit model tags and polarity. The first three unbound branches skip materialization. A conflicting duplicate can keep the earlier declaration and lose the later tag. The same `text_baseline` feeds both `requirement_planner.py:1514–1534,1741–1753` and `merged_vlm_repair.py:189–213`. Existing bound-carrier, negative flag and event flag holds are still called, and `requirement_planner.py:1774–1797` preserves already-bound obligations. An unreadable first reply is a separately documented residual (contract :179). Only the unlocated drop was replayed on all four routes. The sibling map is source-verified.
- **G4 · partial typed context.** `observation_audit.py:2057–2058,2158,2318–2320,2361–2371` builds schema, rendered negative context, and parsed conflict mapping from the same caller-supplied indices. Empty removes the field and defaults to no conflict. Sweep partial, reordered, duplicate, wrong-kind and out-of-range indices, including first chunk and merged/chunk admission at :2959–2979,3005–3007. Keep indices are a sibling context boundary at :1865–1872,2157–2158. Their completeness also depends on the caller-supplied group, while validation checks received keep evidence as scoped by that group. The probe tested empty negative context and explicit conflict. The other variants and keep-context boundary are source findings for the fix task.

### Research and checks

| Question | Primary source | Method | Result |
|---|---|---|---|
| What semantics were approved? | Decision index and full 628–631 archive. A1/A2 task steps and named red-proof tests above. | Read directly. | Model semantics, exact NFC occurrence, and typed evidence remain authoritative. |
| What did the earlier guards guarantee? | Planner contract :102,115,177–179. R2 placement tasks :154 and :310 as cited above. M3 :1041,1175,1240,1332. | Read directly. | Historical guarantees identified by symbol and task line. Parent source lines unavailable under the Git restriction. |
| What happens now? | Existing labelled unit doubles imported from the observed worktree into the scratch probe. | CPU mock-contract execution via the root limiter. | Results in the table. No model quality, latency or final image measured. |

- Recall used the worktree `recall.py` with `--db .tmp/c09trace/recall.sqlite`. Build returned 258 indexed, 6,492 chunks, 0 refused. Queries were `rule-based reading`, `exact NFC` and `unbound text`. Decisions and contracts were then read directly.
- Probe command used canonical project Python with `-B` and the canonical `tools/agent-workflow/test_slot.py -- <same Python> -B -X faulthandler -m pytest -q -s -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp <worktree>/.tmp/c09trace/pytest <worktree>/.tmp/c09trace/test_trace_probe.py`. Import origin was the worktree `src/image_correction/__init__.py`. Probe 1 stopped at the test-helper import. After fixing the scratch import path, 7 probes passed and the NFC fixture preflight rejected the intended hostile reply. A focused delta measured both placement probes (2 passed) while the handcrafted NFC fixture lacked the v3 marker. Final NFC-only delta with explicit v3 passed (1 passed, 7 deselected). The failed harness runs provide no product evidence. No suites were run.
- Configuration impact and audit are N/A. This review edited only this report section and scratch, with no change to runtime, tests, profiles or configuration values. Config profiles, key effects, evidence hash scopes, JSON depth, digest pins, changed-module importer suites, Ruff, mypy and mutants are `not_run` under the scratch-probe-only brief. Network, GPU and provider calls were `not_run`.
- Scratch removal was denied by the PreToolUse host policy. The probe source, pytest temp and 12,521,472-byte recall database were observed within `.tmp/c09trace/`. Cleanup remains pending. All submitted probe processes finished. Git status and exact parent revisions were `not_run` under the Git ban.

### Handoff

- **Current status** REVIEWING. All 13 items classified. Exact parent-source line verification and scratch cleanup are pending.
- **What was already done** Traced A1/A2 and applicable prior contracts. Measured eight distinct mock-contract cases and recorded two exact causal assertions.
- **What the next agent must do** Route F1/F2/G1 together and G4 separately, resolve the F5 candidate-check contract, update both P2 tests, verify exact parent lines and remove the remaining scratch via an authorized cleanup path.
- **What must not be repeated** A lexical veto or prose fallback would violate decisions 589 and 629–631. A generic retry error cannot substantiate placement refusal. Preserve the strict xfails, legacy decoding and evidence pins pending the appropriate fixes.

### C09 test fix round · Step 0 (R-261)

- Unknowns: the current suite may differ from the trace snapshot. A forged group needs a valid clean control and a distinct partial case. A transport failure or fixture preflight can mask the intended assertion.
- Ranked questions: (1) Which placement guard is authoritative? Assert explicit conflict and valid configured admission, plus the pre-dispatch structured-index refusal. (2) Which ambiguities remain? F5 is pending user review, so preserve the fail-closed outcome and document the unresolved supersession. (3) Which of the 21 family files contain other ambiguous oracles? Sweep generic error, retry and non-atomic cases and record the dispositions.
- Plan: `test_text_e2d_review.py` keeps four strict xfails and documents the exact-quote/identity rules. `test_text_expectations.py` keeps nested and mid-word cases, documenting the source-identity guard. `test_edit_rewrite_gate.py` keeps unsafe-reply and F5 refusal oracles with citations. `test_change_kind_plan.py` requires an item-indexed quote refusal plus exact-spelling control. `test_reviewed_placement_planning.py` checks target-index admission, closed conflict outcomes, intact context, and strict xfails for empty and partial forged context. Run one changed-file suite and three focused scratch mutants, then verify style and record exact counts.
- Accepted PM decisions: F1/F2/G1 and G4 stay visible as strict xfails pending separate product tasks. F3, F4/G2, F6, F7 and G3 keep their approved behavior with citations. F5 remains PM decision pending user review. G5/G6 use the measured causal assertions. This accepted-trace round proceeds without another approval stop.
- Configuration impact: none. Test doubles, fixtures and assertions only. No runtime values, external APIs, profiles, or caller contract changes.

### Steps and changed assertions

1. Updated the five trace test files using the accepted decisions. Kept the original repair xfail assertions and the fail-closed rewrite assertions.
   Split placement context integrity from model conflict, supplied controls for both P2 cases, and cited A2 where the outcomes are deliberate.
2. Swept all 21 files listed in §0.1. The observation schema siblings needed a diagnostic assertion and a complete-ledger control, so the changed-file scope grew to seven.
   Kept historical oracles whose purpose is type, wire, identity or integrity refusal. The table below records why those assertions do not stand in for an A2 binding refusal.

| Item and final test file line | Old assertion | New assertion or retained outcome | Reason and citation |
|---|---|---|---|
| F1/F2/G1 · `test_text_e2d_review.py:111–126,174–184` | Four strict xfails for losing unbound text. Comment said the carry had no emitter. | Same four xfails. Comment now identifies the missing issue producer upstream of the called carry. | C09 trace F1/F2. A2 task :169–170, decision 630, planner contract :179. |
| G3 · `test_text_e2d_review.py:492–514` | Repeated quote refuses, unique model declarations bind. Stale comment says old containment veto also runs. | Same assertions, with the repeated-quote and model-declaration cases described directly. | A2 task :165–167, decision 630. |
| F3/F4/G2 · `test_text_expectations.py:225–253,311–333` | Exact unique subquote binds, repeated quote refuses, forged carrier span refuses. Comment attributed forged refusal to cutting a word. | Same outcomes. Forgery test name and comment identify the mismatch between the carrier text and the source excerpt. | A2 task :46,165–169,187, decision 631. Current guard at `text_expectations.py:152–159`. |
| F5/F7 · `test_edit_rewrite_gate.py:349–381` | Unsafe tag-block reply reaches review with no bundle. Non-identical tag candidate refuses as structured-incomplete. | Same assertions. Decision 630 citation on unsafe merged coverage, and a pending-user-review note on whether A2 supersedes M3c structured tag equivalence. | A2 task :163–164 and M3 task :1041,1175,1240. |
| G5 · `test_change_kind_plan.py:207–230` | `atomic=False`, absent completeness, no authored item, any `excerpt_not_found`. | Valid v3 atomic match gives one authored item and zero issues. Change only the quote. Item 0 must have exactly `excerpt_not_found` and `binding_unbound`, with no authored items. | A2 task :165, decision 631. Same code path for case, spacing and accent variants. |
| F6/G6 · `test_reviewed_placement_planning.py:99–156` | Missing placement response produced a generic audit error on the third call. | Supply a valid third reply. Clear proposal reaches review with `placement_not_permitted`; reported conflict returns only `placement_conflicts_with_negation` and no proposal. Empty and out-of-range indices yield `TARGET_UNBOUND`. Unconfigured route names its reason after two calls. | A2 task :161–162,185, decision 630 and `observation_audit.py:1689–1701`. |
| G4 · `test_reviewed_placement_planning.py:229–297` | Asserted acceptance after editing ledger text and forging an empty index set. Separate intact explicit-conflict assertion. | Same original two-negative ledger and clean reply, intact context passes, either reported conflict refuses. Two strict xfails require refusal when only the group indices become empty or partial. | C09 trace G4. A2 task :42,161–162, decision 630. Historical forged-context test `R2_F4_REVIEWED_PLACEMENT_TASK.md:154`. |
| Sweep · `test_observation_audit.py:492–521`, `test_observation_not_applicable.py:210–229` | Generic `ObservationAuditError` on non-atomic ledger or incomplete model coverage. | Complete controls build a schema. Non-atomic ledger identifies `planner_segment_not_atomic`, with accompanying uncovered segments allowed in the replay. Explicit incomplete coverage identifies `planner_segment_uncovered`. Both check the complete-ledger refusal text. | A2 task :163–167, decision 630. `observation_audit.py:254–267`. |

### Class sweep (21 family files)

Searches covered broad exception assertions, repair/retry/exhaustion and authored-false or non-atomic fixtures. G6 was the only placement refusal relying on an absent scripted response. `test_claude_ledger_recheck.py:326` exercises intentional budget exhaustion and zero calls. `test_observation_audit.py:470–487` asserts exact error codes for invalid response and pre-dispatch missing ledger. The repaired placement test at `test_reviewed_placement_planning.py:181–201` supplies both the malformed and repaired replies and checks that only validated evidence survives.

| Other candidates (under `tests/unit/`) | Disposition |
|---|---|
| `test_text_binding.py:72–79,199–244`, `test_text_e2d_review.py:103,231,253`, `test_planner_obs_text_paths.py:331` | `stray` uses false atomicity, but missing quotes exit before the atomicity branch (`requirement_ledger.py:1586–1608`). E2d and repair-detail refusals check explicit binding codes. The non-text and plain-negative counter checks at text-binding :208–235 concern count accounting, with refusal coverage in the adjacent cases. |
| `test_claude_ledger_recheck.py:230–244` | False atomicity is the deliberate delta on a previously bound reply; the test checks the explicit `candidate_ledger_untrusted` lineage and one call. |
| `test_observation_audit.py:318` | The isolated empty-index input hits the direct “edit planning requires violated requirements” check before accessing a requirement (`observation_audit.py:339–340`). Separate schema-shape check. |
| `test_change_kind_plan.py:133`, `test_removal_requested_edit.py:199,206`, `test_planner_obs_text_paths.py:123,463` | Direct wire validators check invalid enum, strict boolean, unknown key and blocking-bit mismatch. The property catches parser-level wire refusals as an allowed outcome before checking bounded replay details. These cases do not call the quote binder or a service retry. |
| `test_text_expectations.py:516`, `test_reviewed_placement_planning.py:65–70`, `test_edit_rewrite_gate.py:270,493,563` | Missing argument, immutable results, review-only authorization, durable mutation matrix, invalid leak cap and non-callable fit input. Each isolates a type, policy or binding boundary with no model retry. The placement candidate already has a validated pre-review plan and exact permission reason at :49–64. |
| `test_correction_gate.py:494,900,1012,1054` | Exception-propagation test checks object identity. Other parametric cases mutate one outcome, invocation or bundle identity claim after building a valid control. These belong to gate identity and integrity, outside A2 quote/refusal behavior. |
| `test_generation_correction_adapter.py:1153–1166`, `test_reviewed_authorizations.py:266–280,821,879,1061` | Result retrieval asserts `correction_result_missing` or a scoped refusal for a foreign artifact. Authorization cases isolate historical schema, legacy provider identity, index mutations, missing attested placement authority and dispatch-token admission. These are store/identity refusals and use no planner retry. |

### Completion report · test fix round

- **Unit and scripted contract checks.** `.tmp/c09fix3/run.ps1 suite` ran the seven table-listed test files through the canonical project Python and root limiter. Child args were `-B -X faulthandler -m pytest -n 2 -q -rxf --tb=short -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp <worktree>/.tmp/c09fix3/bt`. Import origin was the worktree's `src/image_correction/__init__.py`. Exit 0, **296 passed, 0 failed, 6 xfailed in 32.39s**. All output was from CPU unit tests or scripted doubles.
- **Style.** Project Python ran `-B -m ruff check --no-cache`, `-B -m ruff format --no-cache --check` and `-B -m flake8` on the same seven files. Ruff reported exactly `All checks passed!` and format reported exactly `7 files already formatted`. Flake8 emitted no diagnostics. All three exit codes were 0.
- **Scope of evidence.** The six report-only nodes in §P2.7 are in different files. They were left untouched and are `not_run` this round under the changed-files-only command. Their last recorded result is 6 failures. Named config profiles, key-effects, evidence-hash, JSON-depth, digest-pin and importer sets are `not_run` for the same scope reason. GPU, network, provider calls and Git are `not_run`. No runtime or configuration audit rows apply.

| Research evidence | Primary source read directly | Observed or source-verified |
|---|---|---|
| Approved authority and scope | C09 TRACE and the PM decisions in Step 0 above. A2 task :42,46,161–170,185–188. Decision index :157–158,174,183,198. | The tests distinguish approved model declarations, exact source binding and typed context integrity. F5 remains pending. |
| NFC causal branch | `requirement_ledger.py:1586–1608,1730–1735`, `tests/support/planner_payload.py:118–130,207–223`. | Quote lookup precedes atomicity. The fixture preflight would refuse an unbound atomic item before the production binder, so the test changes the quote only after building a valid wire fixture. |
| Placement causal branch | `observation_audit.py:1689–1701,1860–1864,2557–2563,2640–2641` and the changed scripted cases. | The structural target guard, model conflict and full typed context are distinct checks. The two forged contexts reproduce the pending product defect. |

**Strict xfails observed**

- `tests/unit/test_text_e2d_review.py::test_r1_1_a_repair_that_drops_an_unbound_text_still_reads_unverified[claude]`
- `tests/unit/test_text_e2d_review.py::test_r1_1_a_repair_that_drops_an_unbound_text_still_reads_unverified[qwen]`
- `tests/unit/test_text_e2d_review.py::test_r1_1_a_merged_repair_that_drops_an_unbound_text_still_reads_unverified[per_request]`
- `tests/unit/test_text_e2d_review.py::test_r1_1_a_merged_repair_that_drops_an_unbound_text_still_reads_unverified[arm]`
- `tests/unit/test_reviewed_placement_planning.py::test_placement_rejects_dropped_typed_negative_context[empty]`
- `tests/unit/test_reviewed_placement_planning.py::test_placement_rejects_dropped_typed_negative_context[partial]`

**Targeted mutants** via `.tmp/c09fix3/run.ps1 mutants`, which invokes the same limiter and project Python with `-B -X faulthandler <worktree>/.tmp/c09fix3/mutate.py <name>` per mutant. Only the mutated module was copied into each scratch directory. The harness verified the mutant import origin, expected failing call assertions and absence of setup failures.

| Mutant | Scratch mutation | Exact observed kill |
|---|---|---|
| `quote-reason` | `requirement_ledger.py:1734` reports `segment_invalid` for a missing excerpt. | Three assertion failures in the G5 test at :225. |
| `conflict-reason` | `observation_audit.py:2640–2641` reports `UNRESOLVED` for explicit model conflict. | One assertion failure at G6 :120. Clear proposal control passed. |
| `empty-target` | `observation_audit.py:1698` drops the empty target-index refusal. | One assertion failure at G6 :133. Out-of-range sibling passed. |

### Handoff · test fix round

- **Current status** REVIEWING. The seven changed test files passed, with the six intended strict xfails. Three mutants were killed.
- **What was already done** Updated the P2 causal assertions, preserved F1/F2/G1, made G4 visible and recorded the approved behavior and F5 decision status.
- **What the next agent must do** Route the two product fixes, resolve F5 with the user, and remove both named scratch trees after review. The six report-only nodes retain their §P2.7 owners.
- **What must not be repeated** Preserve the strict xfails until the product fixes remove the failures. Require an exact rejection reason for binding and placement. Keep historical evidence and pins intact.

## Worker completion

- [x] Changes: Seven test files and this task-file section. No source, profile, dependency or fixture-builder defaults changed. Changes left uncommitted.
- [x] Checks: 296 passed, 0 failed and 6 xfailed. Three killed mutants. Ruff, Ruff format and flake8 exit 0.
- [x] Cleanup: Suite and all mutant processes exited. Measured retained scratch in `.tmp/c09fix3/` was 674,593 bytes (0.000675 GB). The PM owns cleanup of both named scratch trees per this brief.
- [x] Remaining: Two product fixes, the F5 user ruling, PM cleanup and review. Six report-only nodes were outside the changed-file run.

## AUTO PROGRESS 2026-11-22T19:43:09+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker):
  - `## r3-ci-fix-c09`
  - `M tasks/R3_CI_FIX_C09_TASK.md`
  - `M tests/unit/test_claude_ledger_recheck.py`
  - `M tests/unit/test_merged_vlm_repair_edit_flag.py`
  - `M tests/unit/test_observation_audit.py`
  - `M tests/unit/test_observation_not_applicable.py`
  - `M tests/unit/test_planner_obs_text_paths.py`
  - `M tests/unit/test_text_binding.py`
  - `M tests/unit/test_text_e2d_review.py`
  - `M tests/unit/test_text_expectations.py`
  - `?? tests/unit/test_zz_measure_659.py`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/tests/unit/test_observation_not_applicable.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/tests/unit/test_observation_audit.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/tasks/R3_CI_FIX_C09_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/tests/unit/test_claude_ledger_recheck.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09b/edit_te2.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09b/edit_te.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09b/edit_e2d3.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09b/edit_e2d2.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09b/edit_e2d.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09b/probe_r11.py`
- last assistant text: While that waits, I'll read the 'edit_rewrite_gate' fixtures.
