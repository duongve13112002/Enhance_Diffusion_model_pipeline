> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-FOLD-RELATION

Copied from `tasks/AGENT_TASK_TEMPLATE.md`; the brief is `.tmp/pm-state/briefs/t-fold-relation.msg.md` in the root checkout.

## Brief header (decision 336)

- **Goal:** the requirement ledger resolves the connective of a flagged replacement ("Đổi X thành Y", "change X into Y", "replace X with Y"), so the live edit-vn-02 planner reply reaches reconcile `edit`; the whole bug class is fixed (S31).
- **Done check:** a live-reply fixture test reaches `edit`; every catalogued sibling form is tested; real relation requirements are never folded; a Hypothesis property covers the invariant; Ruff and mypy are clean.
- **Scope:** ledger fold, reconcile and planner prompt code plus their tests (named in Step 0).
- **Run limit:** CPU only; no GPU, network or paid call.
- **Trivial:** no.

## Step 0

**PM ruling (build go): "Structural connective fold (b) chosen by the PM; pending user review."** Unknowns 1-5 answered with the defaults below (flagged event required; `relation`/`event` only; no prompt revision; new `FoldReason` `edit_connective`; the `order_verdicts` follow-up waits for integration).

**Facts read (code inspection, worktree base `45b93598`; the live reply is the stored V22 Haiku output, not a double).** Source "Đổi bát mì trên bàn thành một bát phở bò." The reply flags negative "bát mì" and event "Đổi" (depends_on X). "thành" is an UNFLAGGED `relation`, `change_kind object_replace`, depends_on {X "bát mì", Y "bát phở bò"}. Fold drops "Đổi" (`edit_verb_event`) and keeps "thành" (`fold_edit_fragments`, `requirement_ledger.py:2242`; only flagged events drop, :2306-2330). The audit finds a relation "thành" not applicable, so reconcile ends `needs_review`. The stored V21 edit10 shape is the same link as an unflagged `event` with deps {X, Y}.

**Unknowns, ranked (nothing blocks the plan; defaults in brackets):**
1. Gate the connective fold on a flagged edit event of the segment (brief's wording), or on the flagged negative X alone? [event required: stricter, fail-closed; a reply with only the negative stays in review.]
2. Kinds folded: `relation` and `event` only (the two kinds that can carry `depends_on` on both X and Y)? `entity`, `attribute`, `count`, `identity`, `global`, `negative` never carry that link (entity/count/attribute/identity bind at most the entities inside their span) and stay kept, so the job goes to review (fail-closed). [yes.]
3. Prompt revision (V23) now? It needs a live Haiku re-probe to be evidence and none is allowed here. [no; (b) only.]
4. Folded evidence: new `FoldReason` literal `edit_connective` (additive; old ledgers keep their bytes since `folded_fragments` is omitted when empty). [yes.]
5. T-FOLD-RISKS ordering: its `order_verdicts` gate must also cover this fold after both merge. [see overlaps.]

**Options.** (a) Prompt only (flag or fold the connective into the verb event): depends on model wording, moves every prompt digest, and a model that ignores it (as V22 did) still ends in review; rejected as the guarantee. (b) Structural fold rule: independent of model wording and language, no digest move, fixes the whole class, cannot be proven live now. (c) Both: adds a live-unproven prompt revision on top of (b). **Recommendation: (b).** (c) stays an optional later step once a live probe is allowed (S27, S30).

**Rule (b), `edit_connective`.** Drop a provider-authored item C only when ALL hold (any miss keeps it):
- kind is `relation` or `event`, not flagged (the wire refuses a relation flag), `change_kind` is `object_replace` (a real spatial relation is `layout`/`attribute`, never `object_replace`);
- `explicit_dependencies` is exactly two entity keys {X, Y}, X != Y: X is taken by a flagged negative of its segment (`takes()`: inside its span or declared), Y is an `object_add` entity not taken by any negative;
- the segment holds a flagged `edit_command` event with `change_kind object_replace` that depends on X or Y (the order itself);
- C's span overlaps no other item or entity span (it holds no thing), is not declared as a dependency by another item (`referenced`), shares its span with no other item, and lies in the same segment as X and Y;
- both carriers are retained: the flagged negative is never dropped, Y stays an entity.
No word list; spans, kinds, change kinds and declared bindings only. Its words are credited (as the verb event's are), so coverage holds. A fold that would leave no requirement is not applied.

**Fail-closed allowlist invariant.** `fold_edit_fragments` only ever removes (a) a flagged event of an object-level change kind (existing), (b) a re-spanned flagged negative (existing), or (c) an unflagged `relation`/`event` tagged `object_replace` whose dependencies are exactly {taken X, added Y} and that sits beside a flagged replace event. Hence no relation with another change kind, with any dependency outside {X, Y}, or with an entity that is not taken/added is ever dropped ("đặt X lên bàn", "X next to Y", "put the cat on the table", "replace the cat with a dog next to the sofa").

**Hypothesis property.** For any generated reply (rows over relation/event/entity/attribute/count/negative, flagged/unflagged, depends_on subsets of {X, Y, third entity}, change kinds, spans): the folded result is a subset of the unfolded one; every removed item matches (a), (c) exactly or is a re-spanned negative; no `layout`/non-`object_replace` relation or relation with a dependency outside {X, Y} is ever removed; fold is deterministic and order-independent. Extend `tests/unit/test_ledger_fold.py::test_fold_invariants_hold_for_any_planner_reply` shapes, plus a new property file for the connective.

**Tests (all CPU).**
- `tests/fixtures/fold_relation_live_v22_reply.json`: copy of the live probe reply, labelled live Haiku V22 output; the test builds the ledger, runs the replay-harness stages (audit answers stored/SIMULATED labelled) and asserts reconcile `edit` (`all_mandatory_observations_bound`), exactly one `edit_verb_event` and one `edit_connective` folded.
- Replay variants still failing: noodles kept, count surplus, table changed, other damage, and the stored V21 edit9/edit10 without the verb event (stay `needs_review`).
- Sibling catalogue, one test per row, folded or kept as stated: kind {relation, event; entity, attribute, count, identity, global kept}; flagged/unflagged; `depends_on` {X only, Y only, both, neither, X+third, X+Y+third}; connective forms in vi (thành, bằng), en (into, with, for), de (zu / durch), es (por / con), ja (に), ar (إلى), each at its natural position (between, or after Y), proving no word list; participle form "changed into" (decision 569); added-object path ("add a dog" with `object_add` event and the "with" relation); plain negation edit with no target ("remove the hat", no Y); real relations kept ("đặt bát phở lên bàn", "X next to Y", relation `object_replace` with a third dependency).
- Config/digest: no new setting; run the brief's digest-pin suites unchanged.

**Overlaps with T-FOLD-RISKS (`r3-fold-risks`, tip `37d81230`, merge-base `d9d9744c`; also uncommitted edits in `requirement_ledger.py`, `requirement_planner.py`).** Same function and lines: `FoldedFragment` (+`order_check_sha256`, +validator at `:645`), `fold_edit_fragments` signature (`order_verdicts`), its drop loop (`:2300-2335`) and `FoldedFragment(...)` emission (`:2360-2381`), `_order_has_carrier` and the new `planner_order_candidates`. Mine: a separate helper `_edit_connectives(...)` placed above `fold_edit_fragments`, a 3-line hook in the drop loop, one new `FoldReason` literal, and the kind widening in the `FoldedFragment` validator. **Follow-up after both merge (one line, not done here):** the connective fold must also require the checker's `order` verdict for the flagged event it relies on (`confirmed`), so the checked result stays a subset of the flag-only fold. No change to `requirement_planner.py` prompt text, `requirement_reconciliation.py`, the audit, or any config.

**Prompt revision change (only if option (c) is chosen later).** `PLANNER_PROMPT_REVISION` (`requirement_planner.py:94`) feeds the rendered prompt `sha256` (:2075), so these would move: planner attempt `prompt_sha256` in every stored ledger/evidence, the merged-VLM prompt digest, `vlm_diagnostic` evidence, the five tests that pin `REQUIREMENT_LEDGER_V22` (`test_clarification_contract`, `test_requirement_planner`, `test_planner_wf_fix`, `test_planner_v7_interactions`, `test_planner_contract_v3`) and the digest-pin suites named in the brief; exact set to be measured, not guessed, when (c) is approved. Under (b) none move.

## Task brief

- **Task name:** T-FOLD-RELATION
- **Responsible role:** implementer (Sonnet 5.5, high)
- **Current status:** Step 0
- **What was already done:** live probe `.tmp/requal-1031g/probe-reply.json` (root checkout) shows the unflagged "thành" relation.
- **Ignored evidence paths:** `.tmp/requal-1031g/` and `.tmp/worktrees/r3-integ-1106/.tmp/s-demo2-replay/` (root checkout).

### Research required before code

None: project-owned ledger and fold logic; no external API changes.

### Configuration impact

None as a deployment setting: the fold is a deterministic ledger rule over protocol-bound kinds and change kinds (the same class as `_EDIT_VERB_CHANGE_KINDS`), with no model, path, device, budget, threshold or timeout; it adds one protocol-bound `FoldReason` literal. Retained literals in the changed path: `edit_connective` (protocol-bound), the kind and change-kind sets (protocol-bound).

## Completion report

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What did the live planner emit for the X-to-Y link? | `.tmp/requal-1031g/probe-reply.json` (root checkout), copied to `tests/fixtures/fold_relation_live_v22_reply.json` | raw, content compared equal by script | "Đổi" flagged event deps [X]; "thành" unflagged relation `object_replace` deps [X, Y] | live experiment (one Haiku V22 call) |
| Does the wire allow a flag on a relation? | `requirement_ledger.py` `_FLAGGABLE_KINDS`, flag validator | raw code | no: only negative and event | code inspection |
| Can an attribute/count carry two entity dependencies? | binding diagnostics on a built ledger | experiment (CPU) | refused (`planner_binding_fan_out`), so it cannot arrive as a connective | experiment |

### Step log (two lines per step)

1. Step 0 approved by the PM (b), defaults 1-5. | Task file records the ruling.
2. `FoldReason` + `_FOLDED_KINDS_BY_REASON` (wire), `_edit_connectives` helper, 3-line hook in `fold_edit_fragments`. | No signature change (T-FOLD-RISKS adds `order_verdicts`).
3. Fixture copy (verified equal to the root file), new `tests/unit/test_ledger_fold_connective.py` (103 tests incl. one property), existing property in `test_ledger_fold.py` taught the new reason. | 262 passed over the five fold test files.
4. Mutants 8, contract doc (`contracts/REQUIREMENT_PLANNER.md`), `implementation-notes.md`. | See below.

### Changed files

`src/image_correction/requirement_ledger.py` (FoldReason, `_FOLDED_KINDS_BY_REASON`, `_edit_connectives`, hook), `tests/unit/test_ledger_fold_connective.py` (new), `tests/unit/test_ledger_fold.py` (property tolerates `edit_connective`), `tests/fixtures/fold_relation_live_v22_reply.json` (new), `contracts/REQUIREMENT_PLANNER.md`, `implementation-notes.md`, this file.

### Mutants (decision 110; scratch copy `.tmp/t-fold-relation/mut`, focused tests)

| Id | Mutated line | Result |
|---|---|---|
| M1 | `object_replace` gate removed | killed (`test_a_connective_of_another_change_kind_stays[layout]`) |
| M2 | `len(dependencies) != 2` -> `< 2` | killed (`..._exactly_the_taken_and_the_added_object[X+Y+third]`) |
| M3 | flagged-event requirement (`command.edit_command`) removed | killed (stored V21 edit10 still folds nothing) |
| M4 | span-overlap check broken | killed (`test_a_connective_sharing_or_overlapping_a_span_stays[attribute]`) |
| M5 | no-requirement-left guard `>=` -> `>` | **survived, equivalent**: a connective needs a retained entity and negative, so `dropped == len(requirements)` cannot happen; the guard is the pre-existing belt-and-braces and was not a changed line of mine |
| M6 | added-object (`object_add`) gate removed | killed (`...[X+third]`) |
| M7 | `referenced` guard removed | killed (`test_a_connective_another_item_depends_on_stays`) |
| M8 | "Y not taken by a negative" removed | first run survived (test was vacuous: a duplicate word made the binding refuse the shape), test rewritten with `not_folded` (asserts the ledger is non-empty), re-run killed |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Which replace connective folds (kinds, change kind, dependency set, flagged order, span) | none: deterministic ledger rule, not a deployment, cost, resource or quality choice | the wire validates `FoldedFragment` (reason/kind pairs: `test_a_connective_fragment_round_trips...`) | none needed | n/a: no profile value; `test_the_fold_stays_free_of_profile_values` pins that the helper takes only the bound items | `protocol-bound` (the kind sets, `object_replace`/`object_add`, `edit_connective`) |
| Models, providers, endpoints, devices, VRAM, workers, batch, geometry, steps, retries, deadlines, cache/temp/output paths, lifecycle | not touched | n/a | n/a | n/a | none changed |
| Fixture path in tests | `tests/fixtures/...` | n/a | n/a | n/a | `test-only` |

Every retained literal in the changed path: `"edit_connective"`, `_CONNECTIVE_KINDS` (relation, event), `ChangeKind.OBJECT_REPLACE`/`OBJECT_ADD` = protocol-bound; test row offsets and words = test-only; no `defect`.

### Expected merge conflicts with T-FOLD-RISKS (`r3-fold-risks`, tip `37d81230`)

Textual, in `requirement_ledger.py`: (1) `FoldedFragment` block (their `order_check_sha256` field sits right below `change_kind`, my docstring/validator lines are above/inside `span_follows_the_reason`); (2) `fold_edit_fragments`: my `connectives = _edit_connectives(requirements)`, `change_of.update(...)`, `dropped.extend(connectives)` block sits just before `if not dropped and not respanned:`, and my `reason="edit_connective" if item in connectives else "edit_verb_event",` line is in the `FoldedFragment(` emission they also touch (`order_check_sha256=check_sha,` below `change_kind`). `_edit_connectives` is a new module-level function placed between `_only_command_words_remain` and `fold_edit_fragments` (their `_only_command_words_remain` gains a `confirmed` parameter right above it). Tests: `tests/unit/test_ledger_fold.py` (their 12-line edit and my three small property edits near the end of the file). Follow-up after the merge: gate the connective fold on `confirmed[(command.start, command.end)]` for the flagged event it relies on; `test_the_fold_stays_free_of_profile_values` in my file and `test_no_profile_value_reaches_the_fold` in theirs (signature pin) both need to name `order_verdicts` then.

## Fix round 1 (decision 568; reviews A and B, head `bf69978b`)

Root cause: a new fold reason was added without updating every consumer of the folded-fragment set, and the connective rule had no bound on how many items it may drop.

**Reader sweep** (`folded_fragments` / `FoldReason` / `edit_verb_event` in `src/`, `scripts/`, `contracts/`, `prompts/`, `configs/`):

| Reader | Needs `edit_connective`? | State |
|---|---|---|
| `repair_raises_edit_command` (`requirement_ledger.py`) | yes: repair hold (decision 561) | fixed: a connective fold with no first-reply flagged event is a raise |
| `requirement_planner.py` `_hold_repair_to_first_reply` | yes, through the function above | covered by the fix (test: planner hold) |
| `merged_vlm_repair.py` `repair_flag_refusal` | yes, through the function above | covered by the fix (test: merged hold) |
| `FoldedFragment` validator / `_FOLDED_KINDS_BY_REASON` | yes: wire pair | already done in the first attempt |
| `fold_edit_fragments` emission and credit (`extra` spans) | yes: coverage credit | already done (reason chosen per item; span credited) |
| `ledger_from_planner_payload` (`folded_fragments=() if binding_* issue`) | reason-agnostic | no change |
| `RequirementLedger` field and `exclude_if` hash block | reason-agnostic (empty tuple keeps legacy bytes) | no change |
| `requirement_reconciliation`, audit, evidence/report writers, UI / test-ui | no reader of fragments exists (grep: only the sites above) | no change |

**F1 fix:** `repair_raises_edit_command` also counts `edit_connective` when the first-reply flagged set is empty (conservative: a miss ends in review, never in a fold); docstring updated. Residual, accepted: if the first reply flagged some other event and the repair flags the one the connective rests on, the hold stays silent; the exact form needs the relied-on order span in the fragment (wire change, left to the T-FOLD-RISKS merge, where the `order_verdicts` gate lands).

**F2 fix:** `_edit_connectives` groups qualifying items by their (segment, X, Y) pair and returns only the groups with one item; two or more fold none (fail closed, ledger stays in review).

**Tests** (`test_ledger_fold_connective.py`, 103 → 122; calls 1-2 ran 121, the two-orders test came after, by direct call): review A's F1 probe, planner hold, merged hold (3 first-reply states), hold reason test, two-candidate case in en/vi/de x relation/event x both dependency orders (12), a non-candidate second item does not block, two orders with own pairs fold one each, Hypothesis property "at most one connective fold per pair" (1-3 candidates).

**Mutants (5 + baseline, scratch copy):** M1 `len==1`→`>=1` killed; M2 pair scope dropped survived the first set (no test had two qualifying pairs), test `test_two_orders_with_their_own_pairs...` added, then killed (direct call on the mutated copy); M3 hold ignores connective killed; M4 hold inverted killed; M5 `<=2` killed; baseline passed (223).

**Checks (5 pytest calls):** (1) connective file 121 passed; (2) five fold files + `test_merged_vlm_repair_edit_flag` with `--hypothesis-profile=explore`: 271 passed; (3) `test_ledger_fold_classes`, `test_requirement_ledger*`, `test_requirement_reconciliation*`, `test_requirement_planner*`, `test_planner_*`, `test_clarification_contract`, `test_merged_vlm_repair*`: 999 passed, 1 skipped (pinned research converter unavailable); (4) first mutant run: invalid (scratch lacked `.tmp/`, INTERNALERROR), discarded; (5) mutant rerun above. The new two-orders test ran by direct call (cap reached). Ruff format/check clean on the two changed files; mypy: no error in the changed files (22 pre-existing errors in imported test helpers `config_factories`, `test_contracts`, `test_requirement_planner`, unchanged).
`not_run` (cap of 5 pytest calls): `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites; no config, prompt, schema or digest input changed (one `src` file, docs), CI covers.

**Required integration step (out of scope, T-FOLD-RISKS merge):** review B F-2: gate `edit_connective` on the checker's `order` verdict of the flagged event inside the `any(command ...)` of `_edit_connectives`, pass `confirmed` in, stamp `order_check_sha256` only for a gated connective; add `order_verdicts=None` to `test_ledger_fold_connective.py` direct `fold_edit_fragments` calls (about lines 496, 510 before this round) and name it in both signature-pin tests.

## Handoff

- **Current status:** built and tested; broad test sets result below; no Git write done.
- **What was already done:** fix, tests (live fixture reaches reconcile `edit`; 9-language and kind/dependency/change-kind catalogue; property), 8 mutants, docs.
- **What the next agent must do:** review; integrate with T-FOLD-RISKS (gate the connective on the `order` verdict); a live re-probe of demo 2 with the PM's go.
- **What must not be repeated:** the mutants, the five fold test files (262 passed), ruff/mypy on the changed files.
