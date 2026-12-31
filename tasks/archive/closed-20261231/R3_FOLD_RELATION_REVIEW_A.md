> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 fold-relation review A (adversarial, single pass, decision 112)

Reviewer: Sonnet 5.5 (read-only; scratch under `.tmp/r3-fold-relation-review-a/`, removed). R-IDs: R-261, R-236. Delta: `git diff 45b93598 0c17724e`.

## Step 0 (read-only role, atop the report)

Unknown: whether a reply shape drops a requirement the user asked for. Plan: (1) read `_edit_connectives`, the hook and the repair guards that consume fold output; (2) probe attack shapes through `shapes.ledger` (labelled generated stand-ins, never live); (3) run the five fold files with `--hypothesis-profile=explore` plus the direct ledger/reconciliation/planner suites; (4) three extra mutants. Finish line: a coverage table and a verdict.

## Verdict: FAIL (one P2, repair-flag hold bypassed)

## Findings

### F1 (P2, reproduced): a repair that raises the order-event flag is not caught when the connective is the only fold

- **Bug class:** a new consumer of an existing hold (decision 561: a repair may keep a flag, never turn one on) was not added to the hold.
- **Where:** `requirement_ledger.py:2020-2034` (`repair_raises_edit_command` tests only `fragment.reason == "edit_verb_event"`); the new fold reads the same flag at `_edit_connectives` (`command.edit_command`). Callers: `requirement_planner.py:1567`, `merged_vlm_repair.py:176`.
- **Probe** (`shapes.ledger`, prompt `Replace the cat with a dog.`, rows: entity `the cat` object_replace, entity `a dog` object_add, flagged negative `the cat`, flagged event `Replace` object_replace deps [0], attribute `Replace` deps [0] (shares the event's span, so the verb is not folded), unflagged relation `with` object_replace deps [0,1]):
  `folded == [('edit_connective', 'with')]`, and `repair_raises_edit_command(frozenset(), ledger.folded_fragments)` returns `False`.
- **Observed vs expected:** the first reply flagged no event (`frozenset()`); the repair turned the flag on; the connective is dropped and the hold stays silent. Expected `True` (`REPAIR_RAISED_EDIT_FLAG`, ledger to review). Whenever the verb event itself folds, the old check still fires, so only a flagged event the fold cannot drop (shared span, overlapping entity, no carrier, referenced) opens the gap.
- **Impact:** a repair, not the first reply, decides that "thành"/"into" is a droppable connective; the unflagged first reply would have kept it and ended in review. Bounded: the unfoldable verb event stays in the ledger and is audited, so the observable change is usually small, but the hold is an invariant of this fold family.
- **Minimal fix:** make the hold cover `edit_connective`. Conservative form: any `edit_connective` fragment with an empty first-reply `flagged` set is a raise. Exact form: record the relied-on order span in the fragment (or compare the repaired ledger's flagged-event spans, `flagged_event_spans`) and require it inside a first-reply flagged span. Add the probe above as a tracked test.

### F2 (P3, residual, non-blocking): no length or content bound on the dropped connective

- **Probe** (prompt `Replace the cat with a dog in the same pose.`; two unflagged relations `with` and `in the same pose`, both object_replace, deps [X, Y]): both fold, coverage `trusted` (span is 4 units, credited), so "same pose" is not audited. Longer spans (5+ units) are uncredited and end `needs_review` through coverage, so they fail closed.
- **Why not blocking:** it needs the planner to tag a placement constraint as `object_replace` with exactly {taken, added}; the fold trusts the planner's change kind exactly as `edit_verb_event` does, and the fragment is recorded. Optional tightening: refuse a connective whose span is more than one atomic unit, or one that is a second item over the same {X, Y} pair.

## Attack catalogue (all probes generated stand-ins)

| Attack | Result |
|---|---|
| Relation/event with a real constraint and `object_replace`, deps {X,Y} | Folded (F2); other change kinds, third dependency, X-only/Y-only/none kept (tests + M1, M2) |
| Two replacements in one prompt, `with`/`by` | Each folds on its own pair; mispaired {cat, vase} also folds, but both real pairs stay as entities and negatives (planner error, not a drop of a requested item) |
| X equal to Y | `taken is not added` skips a duplicate-key pair; replacing a thing with a same-text thing keeps both entities (distinct spans); the same-text second mention is refused by the binding (`planner_binding_ambiguous`) |
| Negative taking several entities | `takes()` accepts a declared set; Y taken by any negative blocks the fold (M8) |
| Segments, offsets, Unicode | Lookup keyed `(segment, start, end, kind)`; cross-segment dependency resolves `None` and keeps the item; the nine-language catalogue uses code-point offsets like the rest of the ledger; no new defect |
| Unflagged event that is a depicted action (`chasing`, deps {dog, mouse}) | Kept: the mouse is not taken (D1) |
| Flagged event as the connective | Excluded by `item.edit_command`; dropped once (N2 killed) |
| Order carrier computed on the input list | `_order_has_carrier` counts negatives only, so dropping the connective never removes a carrier |
| `FoldedFragment` wire | `_FOLDED_KINDS_BY_REASON` keyed by the `Literal`; an unknown reason fails the field check first |
| Repair guard | F1 |
| Hypothesis | Five fold files with `--hypothesis-profile=explore` (2000 examples): 262 passed, no property failure |

## Coverage

| Dimension | State |
|---|---|
| Correctness / allowlist invariant | F1, F2; the rest clean |
| Edge and failure paths | clean (no-requirement-left guard unchanged; binding refusals keep items) |
| Security / secrets | clean (no I/O, no config touched) |
| Evidence binding | F1 (flag provenance) |
| Configuration audit | clean (protocol-bound sets, no profile value) |
| Lifecycle / cleanup | clean (no process; scratch removed) |
| Tests | clean; M1-M8 plus N1-N3 killed |
| Docs | clean for the delta |

## Checks run (all foreground, `.venv`, limiter)

1. `test_ledger_fold*` (five files) `--hypothesis-profile=explore -n 2`: 262 passed.
2. `test_requirement_ledger`, `test_requirement_reconciliation`, `test_planner_contract_v3`, `test_requirement_planner`, `test_planner_wf_fix`, `test_planner_v7_interactions`, `test_clarification_contract`: 370 passed.
3. Mutants (scratch copy, `test_ledger_fold_connective.py`, one limiter call driving three runs): N1 "taken by a flagged negative" removed: killed (2 failures); N2 `item.edit_command` exclusion removed: killed (3); N3 "order names X or Y" tie removed: killed (8).
4. `not_run`: Ruff/mypy (the author ran them once on the same bytes), `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, configs sweep, digest-pin suites (no concrete suspicion; no prompt, config or digest input changed).
