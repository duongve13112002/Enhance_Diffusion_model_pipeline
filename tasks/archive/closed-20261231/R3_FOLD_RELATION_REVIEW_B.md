> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R-FOLD-RELATION review B (integration, regressions, tests, docs)

Reviewer: Sonnet 5.5, single pass (decision 112), delta `git diff 45b93598 0c17724e`, R-261, R-236. Read-only; no Git write, no network/GPU/paid call, `.secrets/` not opened, `ANTHROPIC_BASE_URL` unset.

## Step 0 (read-only role)

Unknowns: (1) do the fixture and the real stages reach `edit`; (2) is the repair hold (`repair_raises_edit_command`) a sibling site of the new fold; (3) does the T-FOLD-RISKS merge need more than the listed follow-up. Plan: read the diff and callers, run probes on a scratch dir (`.tmp/rvb/`), run the four pytest calls. Finish line: coverage table plus verdict.

## Verdict: PASS (no P0-P2). Two P3 and two merge notes for the integrator.

## Findings

| Id | Sev | File:line | Finding | Evidence |
|---|---|---|---|---|
| F-1 | P3 | `requirement_ledger.py:2020-2034` (`repair_raises_edit_command`) | The repair hold only counts `edit_verb_event` fragments, but `edit_connective` also rests on the flagged event. A repair that newly flags an event that cannot itself fold (span 0-10 overlapping entity "bát mì") folds "thành" without tripping the hold. Probe `.tmp/rvb/probe_repair.py`: first reply folds `[]`, repaired folds `[edit_connective 20-25]`, `repair_raises_edit_command(frozenset(), fragments)` is `False`. With the event on 0-3 (the live shape) the verb event also folds and the hold is `True`. Not blocking: in the False case the unfoldable flagged event stays an audited requirement ("Đổi bát mì", event), so the job still needs an answer for it; no reproduced trusted wrong pass. Minimal fix: count `edit_connective` too (`fragment.reason in {...}`) and update the docstring ("drops only a flagged event"). | reproduced (probe), consequence reasoned |
| F-2 | P3 | `tasks/T-FOLD-RELATION.md:110-112` | The merge-conflict list is incomplete (see below): `order_verdicts` becomes required in `r3-fold-risks` (uncommitted), so `tests/unit/test_ledger_fold_connective.py:496,510` (`fold_edit_fragments(...)` without it) break after the merge; not a textual conflict. | reasoned from `git -C ../r3-fold-risks diff 37d81230` |

## Checks

1. **Live reply through real stages.** `live_ledger()` runs the real `RequirementPlannerService.plan` over the stored reply (scripted transport), `assemble_audit_plan`, `AuditPlan.validate_payload`, `reconcile_audit_plan`. `test_the_live_reply_reaches_reconcile_edit` asserts recommendation `edit`, outcome `EDIT`, code `all_mandatory_observations_bound`; the fold gives exactly `edit_verb_event` + `edit_connective` (relation 20-25). The off-switch twin (`_edit_connectives` patched to `[]`) ends `needs_review` / `observation_unresolved`, so the test is not vacuous. Fixture: every key of root `.tmp/requal-1031g/probe-reply.json` compares equal (script `.tmp/rvb/cmp.py`), only `_label` added; labelled live Haiku V22, not a double. Audit answers are labelled SIMULATED in the test.
   Unfaithful variants: stored V21 edit9/edit10 (`ledger_fold_shapes.EDIT9/EDIT10`) fold nothing and keep "thành" (`test_the_stored_unflagged_replies_still_fold_nothing`, both rows) so they stay `needs_review`. The noodles-kept candidate is a failed requirement (`test_the_noodle_bowl_kept...`). Count surplus, table changed, other damage are stage 8-9 verifier/result-gate variants (`s-demo2-replay/report.md`); the delta changes only ledger folding, and the folded live ledger has the same requirement set as the report's faithful SIMULATED V22 case (negative, entities, "trên bàn", "một"), so those stages see unchanged inputs. Not re-run (`not_run`: no replay harness in the tracked tree, verifier code untouched).
2. **Ledger evidence compatibility.** `FoldedFragment` validator: `_FOLDED_KINDS_BY_REASON` equals the old rule for the two old reasons (EVENT / NEGATIVE), adds `edit_connective` -> relation|event. `folded_fragments` keeps `exclude_if` empty, so old ledgers keep their bytes (legacy validators at `:786-795` unchanged). Round trip, `sha256` equality and the reason/kind refusals: `test_a_connective_fragment_round_trips...`. No prompt text, `PLANNER_PROMPT_REVISION`, config, schema file or contract version changed (diff touches one `src` file); no JSON-schema pin of the ledger exists (grep). Digests checked: the digest-pin suites below plus `test_requirement_ledger*`, all green.
3. **Merge with T-FOLD-RISKS** (`git -C ../r3-fold-risks diff 37d81230`, committed tip already has `order_verdicts` as a keyword in `fold_edit_fragments`, uncommitted work makes it required in `ledger_from_planner_payload`/`fold_edit_fragments` and touches about 45 tests). The listed conflicts are right (FoldedFragment block, drop loop, emission with `order_check_sha256=check_sha`, `_only_command_words_remain` gaining `confirmed`; the 12-line `test_ledger_fold.py` overlap). Missing from the list:
   - the connective tests call `fold_edit_fragments` directly (`test_ledger_fold_connective.py:496,510`): they need `order_verdicts=None` once it is required;
   - after the merge the emission line stamps `order_check_sha256=check_sha` on a connective that no checker verdict gated: the evidence would say a check let it fold. The gate must come with the merge, not later.
   Planned follow-up is directionally right but not complete: (a) gate inside the `any(command ...)` of `_edit_connectives` on `confirmed[(command.start, command.end)]` when `confirmed` is not None (the connective relies on whichever flagged command names X or Y, so that command must be confirmed, not just any); (b) pass `confirmed` into the helper (its signature pin `test_the_fold_stays_free_of_profile_values` then names it); (c) F-1 (repair hold); (d) `planner_order_candidates` needs no change (it already lists every flagged event); (e) tests: a checker `keep` verdict for the flagged event keeps "thành"; the stamped sha equals the check's `response_sha256`.
4. **Docs vs code.** `contracts/REQUIREMENT_PLANNER.md:107` matches `_edit_connectives`: kinds relation|event, unflagged, `object_replace`, exactly two entity dependencies (X taken by flagged negative, Y `object_add` not taken), flagged `object_replace` event naming X or Y, no overlap, nothing depends on it, no word list. `implementation-notes.md` entry matches and labels the live effect `not_run`. Both name the open `order_verdicts` gate. Task file claims (8 mutants, M5 equivalent, 103 tests) are consistent with the test file layout; mutants not re-run (decision 110, reviewer samples 0 here: code riskiest part probed by F-1 instead). Docstring of `repair_raises_edit_command` becomes stale with the fold (F-1).

## Tests run (4 pytest calls max, via `test_slot.py`, `-n 2`, foreground)

| # | Set | Result |
|---|---|---|
| 1 | `test_ledger_fold*`, `test_requirement_ledger*`, `test_requirement_reconciliation*`, `test_requirement_planner*`, `test_planner_*` (incl. `test_planner_flag_replay`, `test_planner_contract_v3`, `test_planner_wf_fix`, `test_planner_v7_interactions`), `test_clarification_contract` | 1218 passed, 1 skipped (pinned research converter unavailable) in 333 s |
| 2 | `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral` | 1138 passed, 1 warning (starlette deprecation) in 1191 s. The call ran past the 10-minute foreground limit and was auto-moved to the background by the tool; it finished and nothing was left running |
| 3-4 | configs sweep (`rg -l "configs/" tests`, 377 files) | `not_run`: call 2 (7 files) alone took 20 min, so 377 files cannot fit two bounded foreground calls. The delta changes no config, profile, key or default (one `src` file), and `test_config_key_effect` passed; CI covers the sweep |

## Coverage table

| Dimension | Result |
|---|---|
| Live reply -> reconcile `edit` | clean |
| Unfaithful / stored V21 shapes | clean (stage 8-9 variants `not_run`, inputs unchanged) |
| Ledger bytes, `FoldedFragment` round trip, digests | clean |
| Repair hold sibling site | F-1 (P3) |
| Merge with T-FOLD-RISKS | F-2 (P3) plus gate details in check 3 |
| Fail-closed structure (kinds, change kind, dependency set) | clean (read; adversarial shapes are reviewer A's) |
| Configuration audit (no new setting, protocol-bound literals) | clean |
| Lifecycle / cleanup / secrets | clean (no process, server or credential involved) |
| Tests | clean (live fixture, catalogue, property, 8 mutants reported) |
| Docs | clean, one docstring to refresh with F-1 |
