> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 fold relation: delta review of fix round 1 (decision 112, step 4)

Head reviewed: `git diff bf69978b e5476590` (4 files). R-IDs: R-261, R-236. Reviewer: Sonnet 5.5 (effort as set by the host; not verified by me).
Step 0 (read-only role): unknowns none; plan = read the delta, sweep readers, probe siblings, run the named tests, at most 3 mutants.

## Verdict: PASS

No P0-P2 defect. Three P3 notes (test gaps; nonblocking).

## 1. F1 and F2 status

| Finding | Status | Proving test (file `tests/unit/test_ledger_fold_connective.py`) |
|---|---|---|
| F1 (repair hold ignores `edit_connective`) | **Fixed (conservative form)**; exact form deferred, see section 3 | `test_review_a_f1_only_the_connective_folds_and_the_hold_sees_it` (review A's probe: only the connective folds, the hold sees it), `test_the_planner_hold_refuses_a_repair_that_only_the_connective_fold_reveals` (real `_hold_repair_to_first_reply`), `test_the_merged_hold_refuses_a_connective_fold_the_first_reply_did_not_flag` (real `repair_flag_refusal`, first reply None / unflagged / flagged), `test_the_hold_reads_the_connective_reason_not_only_the_verb_reason` |
| F2 (at most one connective per order and (X, Y) pair) | **Fixed** | `test_two_connective_candidates_over_one_pair_fold_neither` (12 cases: en/vi/de x relation/event x both dependency orders), `test_a_fold_never_removes_two_items_over_the_same_order_and_pair` (Hypothesis, 1-3 candidates), `test_a_second_item_that_is_not_a_candidate_does_not_block_the_connective`, `test_two_orders_with_their_own_pairs_fold_one_connective_each` |

## 2. Sibling probes

**Reader sweep: complete.** `rg folded_fragments|FoldedFragment|fold_edit_fragments` over `src/`, `scripts/`, `configs/`, `prompts/` hits only `requirement_ledger.py`, `requirement_planner.py` (`_hold_repair_to_first_reply`, line 1567) and `merged_vlm_repair.py` (`repair_flag_refusal`, line 176). `edit_verb_event` and `FoldReason` occur only in `requirement_ledger.py` (the `Literal`, `_FOLDED_KINDS_BY_REASON`, the emission and `repair_raises_edit_command`). Both hold callers go through `repair_raises_edit_command`, so one fix covers both. No other reader of the fragment set exists (matches the sweep table in the task file).

**F2 grouping bypass.**

| Form | Result |
|---|---|
| Different segments | Not reachable: both dependency entities are looked up with `item.segment.index`; the pair key also carries it. |
| Duplicate or overlapping spans | Not reachable: an item whose span overlaps any other item is never a candidate, so equal-span duplicates exclude each other (and fold neither). |
| X and Y swapped (`(0,1)` vs `(1,0)`) | Same group: the key is a `frozenset` of the resolved (taken, added) ends, not the dependency order. Covered by the 12-case test. |
| Event-kind second item | Same group: the key ignores the item kind. Covered by the 12-case test. |
| Same taken X, different added Y1/Y2 | Each pair keeps its own connective (probe `probe_same_taken_two_added_each_folds`, my own, passes; wording "vase or into bowl", an earlier "with ... with" shape was refused by the binding as ambiguous, so it proved nothing). |
| A flagged second item over the pair | Not a candidate (`edit_command`/`requested_edit` excluded), so it never counts toward the group. |

**F1 conservative form vs the live reply.** The live fixture reply flags the event "Đổi", so its first-reply flagged set is non-empty and the connective is not a raise. Probe `probe_live_reply_passes_hold`: `repair_raises_edit_command(spans, ledger.folded_fragments)` is `False` and `repair_flag_refusal(first=live reply, repaired=live ledger)` is `None`. `test_the_live_reply_reaches_reconcile_edit` still passes (EDIT, `all_mandatory_observations_bound`). A connective fold only exists when a flagged `object_replace` command event is in the same ledger, so an empty first-reply flagged set while the repair has such a fold is by construction a repair that turned the flag on. The conservative form therefore has no false positive on a faithful reply that flagged any order (a first reply that was unreadable, or flagged nothing, is held in the same way the existing verb fold already is).

## 3. The stated residual

The hold stays silent when the first reply flagged some other event and the repair flags the one the connective rests on, and that event is not itself folded. Judgement: **safe to defer to the T-FOLD-RISKS integration.**

- The dropped item is the connective: a span with no thing (overlaps no item, nothing depends on it), whose change kind is `object_replace`. Losing its audit row cannot hide a failed object, count, attribute or identity.
- A repair-raised flag on a foldable verb is still caught by the `edit_verb_event` rule. The residue needs a first reply that flagged a different event, a repair that flags a second one and a verb that cannot fold (an attribute shares its span), all at once.
- The fold still needs a flagged negative taking X, an unflagged `object_add` Y and the full structure; a miss ends in review, not a fold.
- The planned `order_verdicts` gate on the same fold (recorded in the task file as a required integration step) closes it exactly.

## 4. Mutants (3, scratch copy `.tmp/delta/scratch`, direct-call runner over the 12+ F1/F2 tests plus 2 probes; baseline all pass)

| # | Mutant | Result |
|---|---|---|
| M1 | pair key uses the taken object only (drops the added end) | killed only by my probe `probe_same_taken_two_added_each_folds`; **no tracked test** has two qualifying pairs sharing X (P3 test gap N1) |
| M2 | hold counts every non-verb fold reason (so `requested_edit_negative_respan` too) with an empty first-reply flagged set | **survived** (P3 note N2: no tracked test for the respan fragment under an empty flagged set; outside the delta, a respan needs a flagged command event so it is likely unreachable) |
| M3 | hold counts a connective only when its kind is relation (an event-kind connective escapes) | killed only by my probe `probe_event_kind_connective_hold`; **no tracked test** pins the hold for an event-kind connective (P3 test gap N3) |

Probes are not promoted to tests (read-only role); the PM may add N1 and N3 as tracked tests, optional.

## 5. Checks run (3 pytest calls, foreground request, `.venv`, `-n 2`, through `test_slot.py`)

| # | Command set | Result |
|---|---|---|
| 1 | `test_ledger_fold.py`, `_carrier`, `_classes`, `_connective`, `_marker`, `test_merged_vlm_repair_edit_flag.py`, `--hypothesis-profile=explore` | 299 passed (58.7 s) |
| 2 | `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral` | **Incomplete**: the tool moved it to the background (test slots were held by other agents) and stopped it at the 10 min limit at 94 % progress, 0 failures shown. Not counted as a pass. |
| 3 | `test_auto_reference_off_golden`, `test_vlm_provider_neutral`, `test_call_limit_null`, `test_object_fit_config` (rerun of the digest-pin files) | 867 passed (219 s) |

`not_run`: the tail of call 2 for `test_config_key_effect`, `test_evidence_hash_scopes` and `test_json_depth` (they ran first in the order and showed no failure in the 94 % that completed, but no completion line exists, so I do not claim a pass); the configs sweep (`rg -l "configs/" tests`), per the brief; Ruff/mypy (author ran them once, no reviewer suspicion). No call, GPU or network used; `.secrets/` untouched; no Git write.

## 6. Coverage table

| Dimension | State |
|---|---|
| Correctness of the F1 change | clean (conservative, by construction no false positive when the first reply flagged an event) |
| Correctness of the F2 change | clean |
| Edge and failure paths (segments, duplicates, swap, event kind, same-X) | clean, probed |
| Security / secrets | clean (no secret path, no credential read) |
| Evidence binding | clean for this delta; `order_check_sha256` gate stays the integration step |
| Configuration audit | clean: no config, profile, prompt, schema or digest input changed; the new literal is the `"edit_connective"` wire reason (protocol-bound) |
| Lifecycle / cleanup | clean (pure functions; scratch removed) |
| Tests | P3 gaps N1, N3 (and N2 note) |
| Docs | clean: the contract paragraph and the task file match the code |

## 7. Findings index

| ID | Sev | Finding | Blocks |
|---|---|---|---|
| N1 | P3 | no tracked test for two qualifying pairs that share the taken object (M1 survives the tracked suite) | no |
| N2 | P3 | M2 survives: hold behaviour for `requested_edit_negative_respan` under an empty flagged set is unpinned | no |
| N3 | P3 | no tracked test for the hold with an event-kind connective (M3 survives the tracked suite) | no |
| R1 | residual | F1 exact form (relied-on order span) needs a wire change; deferred to T-FOLD-RISKS, safe (section 3) | no |
