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

## AUTO PROGRESS 2026-11-22T19:14:57+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker):
  - `## r3-ci-fix-c09`
  - `M tests/unit/test_change_kind_plan.py`
  - `M tests/unit/test_merged_vlm_repair_edit_flag.py`
  - `M tests/unit/test_planner_attempt_detail_merged.py`
  - `M tests/unit/test_planner_obs_text_paths.py`
  - `M tests/unit/test_planner_v7_interactions.py`
  - `M tests/unit/test_removal_change_kinds.py`
  - `M tests/unit/test_removal_requested_edit.py`
  - `M tests/unit/test_text_binding.py`
  - `M tests/unit/test_text_e2d_review.py`
  - `M tests/unit/test_text_expectations.py`
  - `?? tasks/R3_CI_FIX_C09_TASK.md`
  - `?? tests/support/planner_payload.py`
  - `?? tests/unit/test_zz_measure_659.py`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09fix/classify.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09fix/mig_text6.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09fix/mig_text5.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09fix/map_unbound2.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09fix/mig_text4.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09fix/map_unbound.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09fix/mig_text3.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09fix/mig_text2.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09fix/mig_text1.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/c09fix/mig_builder2.py`
- last assistant text: I'll append via Edit, anchoring on the last line of Step 0.
