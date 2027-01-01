> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 ledger fold: pre-mortem (decision 130)

Kind: review, read-only. R-IDs: R-261, R-236, R-259. Base `312391f9`; the worktree already holds the implementer's draft (fold in `requirement_ledger.py:2074-2200`, `pending_recheck_ids` in `requirement_reconciliation.py`), so probes below target the draft too. Nothing was run; every "expected" is a requirement for the tracked test, and every "reasoned" claim names its code path. Test files go under `tests/unit/`; names are proposals.

Fail-closed invariant to state in the code and the tests: **an item leaves or changes in the audited ledger only if the structural allowlist matches exactly; otherwise it is kept unchanged; every dropped or narrowed word stays covered; no remaining requirement changes kind, status or edit permission; and "pending" is never an attestation.**

Suites that must stay green (every changed module): the configs sweep (`rg -l "configs/" tests`), `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_object_fit_config.py`, `test_call_limit_null.py`, `test_auto_reference_off_golden.py`, requirement planner, ledger, observation audit, reconciliation, observation verify, audit service suites, and all suites importing `requirement_ledger`, `requirement_reconciliation`, `observation_audit`, the five `ledger_from_planner_payload` callers.

## A. Unicode and spelling (E, Q2A)

| # | Probe input | Expected | Test name |
|---|---|---|---|
| A1 | edit10 prompt in NFC vs NFD ("Đổi bát mì ... thành"), same planner reply re-spanned to each form | Both forms bind (or both refuse) identically; fold result and `folded_fragments` offsets are in the form's own code units; ledger sha differs only through the prompt digest; no fold on one form only | `test_fold_nfc_nfd_equivalent_structure` |
| A2 | Zero-width joiner or space (U+200B, U+200D, U+FEFF) inside "thành" or between "Đổi" and "bát mì" | Span still covers the word; coverage verdict equals the unfolded one; credited span covers the invisible run (no `words_uncovered` from a zero-width unit) | `test_fold_zero_width_inside_folded_span_keeps_coverage` |
| A3 | Chinese "把面换成牛肉面" (no spaces), Japanese, Thai: event "换成" tagged object_replace with deps | Fold decided on spans only; a 1-code-point span folds the same as a 6-code-point one; an entity adjacent (not inside) keeps the event foldable; contained entity keeps it | `test_fold_scripts_without_spaces_structure_only` |
| A4 | Arabic or Hebrew RTL prompt, mixed with a Latin entity (bidi controls U+202E, U+200F) | Offsets are logical code-point offsets; no reordering; fold and re-span identical to the LTR mirror; bidi control inside the span does not make two spans "equal" or "contained" wrongly | `test_fold_rtl_and_bidi_controls_logical_offsets` |
| A5 | Combining marks: entity "bát" with the tone mark in a separate code point, event span ending between base and mark | Binding refuses a mid-grapheme span (existing binding rule) and the fold never sees it; if the bind accepts it, the fold must not narrow a negative to a span that splits a grapheme | `test_respan_never_splits_grapheme` |
| A6 | Homoglyph or case variants ("Thành" vs "thành") on two events in one prompt | Fold keys on spans, never on text; no per-language list anywhere (S27); source-scan test: the fold code contains no string literal other than reason codes | `test_fold_has_no_word_list_literals` (AST scan) |
| A7 | Emoji or astral code points (UTF-16 surrogate pairs) before the folded span | Offsets stay code points (no UTF-16 mix-up) in `FoldedFragment` and `credited` | `test_fold_offsets_astral_prefix` |

## B. Negation and quantity (Q2A, E, Q1A)

| # | Probe input | Expected | Test name |
|---|---|---|---|
| B1 | A real negative "không có chó" / "no dogs" with `requested_edit` wrongly set by the model on an edit job | Re-span narrows it to "chó" only if the pair matches exactly; the stored `FoldedFragment` records original and kept span; the audited text stays the entity's own words. A residual: flag spoofing is a planner error, so the test pins that the negative stays NEGATIVE kind and is still audited (F1: never exempted) | `test_respan_keeps_negative_kind_and_audit` |
| B2 | Negative with a quantity or exception inside: "no more than two dogs", "không quá hai con chó", "no dogs except the black one", "not the red bowl" (attribute inside) with `requested_edit` | The re-span would drop the quantity or exception and make the check stricter or different. Re-span only when the negative's whole span minus the entity span contains no bound item of kind count, attribute, relation or identity (check on bound items, not words) | `test_respan_refused_when_negative_holds_count_or_attribute` |
| B3 | Negative containing two entities ("Đổi bát mì và bàn") | `len(contained) == 1` fails: kept unchanged, stays `NOT_APPLICABLE`-prone, ends `needs_review` (fail closed), not a silent pick | `test_respan_two_contained_entities_keeps_item` |
| B4 | Real count "ba quả táo" / "three apples", edit job, count dependent on the entity | The count row is never folded by E or Q2A (only EVENT and flagged NEGATIVE are touched); count route still receives it | `test_fold_never_touches_count_rows` + extend `test_count_refs_538.py` |
| B5 | Q1A: count "một" SATISFIED from the source image while its entity is VIOLATED and in `edit_requirement_ids` | `pending_recheck_ids` contains it; reconcile does not add `observation_dependency_conflict`; the count is NOT written into preserve goals; the plan does not name it as a fact | `test_pending_recheck_count_dependent_of_edited_target` |
| B6 | Pending item attested from the source: run the whole path (reconcile, `assemble_audit_plan`, support assembly, final verdict) with the post-edit verifier returning `cannot tell` for the pending count | Final result is unverified or review, never `completed_attested`; no receipt cites the source-image SATISFIED as attestation of the count; count route stays the only attester (decisions 309, 316) | `test_pending_count_never_attested_from_source` |
| B7 | Pending dependent of a dependency that is VIOLATED but not in `edit_requirement_ids`, or UNVERIFIABLE, or NOT_APPLICABLE | Not pending; conflict kept | `test_pending_requires_every_blocker_violated_and_edited` |
| B8 | Pending applied to a NEGATIVE dependent: "no cat" SATISFIED while its dependency is VIOLATED and edited | Must not turn a negative SATISFIED-from-source into an exemption: either excluded from pending (kind negative never pending) or still re-judged post-edit with an F1 test. Draft `pending_recheck_ids` has no kind filter: decide and pin | `test_pending_kind_scope_negative_and_relation` |
| B9 | Pending item that is a layout relation, attribute or identity of the edited object | It is left out of preserve; confirm the editor then receives no instruction to keep it, and the post-edit verifier still judges it; pin that dropping from preserve does not lower the verifier's checks | `test_pending_item_still_verified_post_edit` |
| B10 | A genuine event the user wants added: "add a dog catching a ball" (event "catching", object_add, declared deps [dog, ball], no contained entity, unique span) on an edit job | E's allowlist matches it and drops the action check; the words stay credited, so coverage hides the loss. The structural rule cannot tell it from "thành". Highest residual of E. Either tighten (e.g. fold only when every declared dependency is an entity that has its own change-kind-carrying requirement, and the event span holds only the verb unit) or record it as an accepted residual with the user, and pin today's behaviour in a test with a visible comment | `test_fold_event_with_real_action_residual` |
| B11 | Event with `object_remove` carrying content: "remove the dog that stops barking" | Same class as B10; kept if it contains an entity; folded if not. Pin | `test_fold_remove_event_class` |

## C. Identity and binding (E, Q2A)

| # | Probe input | Expected | Test name |
|---|---|---|---|
| C1 | Wrong dependency: negative declares deps [bàn] while its span contains entity "bát mì" | `declared != {target_key}` -> unchanged (draft checks it); also declared `[]`, declared two keys, declared key to an entity outside the span | `test_respan_declared_dependency_must_equal_contained_entity` |
| C2 | No declared deps, inference finds one contained entity | Re-span allowed; with two inferred -> unchanged | `test_respan_inferred_dependency_single_entity_only` |
| C3 | Spoofed `requested_edit` on a non-negative (event, count) | Never respanned; event with `requested_edit` is excluded from E (draft `not item.requested_edit`) | `test_requested_edit_flag_only_honoured_on_negative` |
| C4 | Provider-authored vs structurally minted items: item minted by the binder (`provider_authored` false) | Never folded or re-spanned | `test_fold_ignores_non_provider_items` |
| C5 | Job-kind spoofing: a generation prompt "a man holding a cup" with event "holding" tagged object_add and deps | `edit_instruction=False` -> ledger bytes and digest equal the pre-change ones (pin edit10, edit9 and a generation golden); any non-bool value (`1`, `"True"`, `None`, numpy bool, `0`) raises `ValueError`; omitted keyword raises `TypeError` | `test_edit_instruction_required_strict_bool`, `test_generation_ledger_never_folds` |
| C6 | Caller wiring: the five production callers (`requirement_planner.py` x2, `prompt_enhancement.py`, `reviewed_ledger.py`, `vlm_diagnostic.py`) | AST scan: each passes a literal `False` today; a future `True` must come from one typed marker, test fails if a caller passes a bool derived from prompt text, the prompt, a profile string or a filename | `test_edit_instruction_callers_pass_false_literal` |
| C7 | A reviewed or replayed ledger (`reviewed_ledger.py`, `ReviewedPlanReplay`) rebuilt from the stored planner payload with `edit_instruction=False` while the stored ledger was folded | Replay must reproduce the same ledger sha or refuse; never silently produce an unfolded ledger under the folded run's evidence | `test_replay_rebuild_matches_folded_ledger_or_refuses` |
| C8 | Span overlaps: the folded event overlaps (not contains) an entity; the event equals the span of a count; two events share a span; a re-spanned negative's new key equals an existing negative key | Overlap with an entity -> `inside()` finds no containment, so E would drop it; add an explicit test of partial overlap (decide: keep). Equal span with any other item -> kept. Duplicate re-span key -> kept (draft handles `new_keys`) | `test_fold_partial_overlap_equal_span_duplicate_key` |
| C9 | Item referenced by another item's explicit dependency | Never dropped or re-spanned (draft `referenced` set). Hypothesis: for any generated payload, every `explicit_dependencies` key still resolves after the fold | `test_fold_property_dependencies_still_resolve` (Hypothesis) |
| C10 | Different segments: event in segment 0, entity span of equal offsets in segment 1 | `inside()` matches `segment.index`; test both | `test_fold_containment_is_per_segment` |
| C11 | Hypothesis invariant: for any generated bound-item list and any flags, `fold(items)`: removed items are only provider EVENT with object-level change kind or re-spanned flagged NEGATIVE; no entity, count, attribute, identity or relation ever removed or re-spanned; kinds of remaining items unchanged; coverage verdict equals the unfolded verdict; output independent of input order | Property holds under `ci` (derandomized) and `explore` profiles | `test_fold_property_allowlist_invariant` (Hypothesis) |

## D. Six reconciliation sites disagreeing, and the post-edit view

The six `reconcile_audit_plan` sites: `audit_service.py:1185`, `correction_gate.py:632,934,1057,1400`, `correction_review_operator.py:2379,3578`, `automatic_placement.py:1283`. Each recomputes from `(ledger, plan)`. Reasoned: the draft keeps `pending_recheck_ids` a pure function and `reconcile_qwen_observations` enforces `edit_ids == violated` after the pending step.

| # | Probe | Expected | Test name |
|---|---|---|---|
| D1 | Same fixture (edit10 ledger + stored replies) through all 6 sites (use each function's own entry or a parametrised test that calls the site's wrapper) | Same outcome and reason codes; no site sees a conflict another site accepts | `test_all_recompute_sites_agree_on_pending` |
| D2 | `assemble_audit_plan` passes all VIOLATED as `edit_ids`; reconcile uses `plan.edits[*].requirement_ids`. Craft a plan where a violated requirement has no edit (proposal missing, global scope, unsupported) | `assemble` marks the dependent pending (skips preserve) while reconcile reports conflict or `observation_edit_coverage_incomplete`; the result is review in both, and no preserve list drops the dependent in an accepted plan. Pin: plan accepted => `pending(assemble) == pending(reconcile)` | `test_pending_assemble_equals_reconcile_when_plan_accepted` |
| D3 | Stored plan from before the change (no pending rule at the time) re-reconciled by `correction_gate.py:934,1400` | Old plan in review stays in review or becomes valid; no already-attested artefact becomes invalid or the reverse without a refusal reason | `test_old_review_plan_rereconcile_stable` |
| D4 | Plan validator (`AuditPlan.validate_payload`) with preserve omitting a SATISFIED requirement | Validator does not require "all satisfied requirements are in preserve" or else the rule is updated with the same helper; probe with `preserve = [(default)]` | `test_audit_plan_validate_accepts_pending_exclusion_from_preserve` |
| D5 | Dependency cycle or self-dependency among ledger items (A depends on B, B on A) | `pending_recheck_ids` terminates, nothing pending where the only blocker is itself pending (non-transitive: statuses are source statuses) | `test_pending_cycle_and_self_dependency` |
| D6 | Chain: A SATISFIED depends on B SATISFIED(pending) depends on C VIOLATED edited | A has no non-SATISFIED dependency, so A is not pending and A stays in preserve although its truth rests on C. Decide: transitive pending or keep; pin | `test_pending_transitive_chain` |
| D7 | Missing status key: `statuses[dependency]` for a dependency absent from observations (a coverage gap) | Refusal reasons from the existing coverage checks come first (`expected` check at `:182`); no `KeyError` from the new helper | `test_pending_helper_missing_status_refuses_not_raises` |
| D8 | Post-edit verifier (`observation_verify._answers_for`, `:103-115`) on the folded ledger | Folded event is absent, so no NOT_APPLICABLE problem; pending count is offered `satisfied / violated / cannot tell`, never `not applicable` (it is not in `not_applicable_kinds`); a folded or pending item never makes `completed_attested` by itself | `test_post_edit_verifier_ledger_has_no_folded_fragment` |
| D9 | The verifier still sees the re-spanned negative as a negative (R-259 text), and the original entity "bát mì" requirement | Entity "bát mì" SATISFIED in source stays an edit-set peer: after the edit it will be VIOLATED (the bowl is gone); confirm the post-edit verifier does not read this as a failure of the intended edit (pre-existing edit9 shape). Pin the expectation and the owner | `test_post_edit_verifier_removed_target_entity_not_a_failure` (or document `not_run`) |
| D10 | Evidence binding: `ledger.sha256` includes `folded_fragments`; `planning_evidence`, audit receipts, `ReviewedPlanReplay` bind that sha | Changing a folded offset changes the sha; an audit against the unfolded ledger sha is refused; empty `folded_fragments` is omitted so the digest-pin suites stay green | `test_folded_fragments_in_sha256_and_omitted_when_empty` |
| D11 | Pending ids carried to the preserve list in `visual_verifier.preservation_goals` or other consumers of `preserve` | A pending item is not demanded as preserved in verification either; consumers read the same plan field | `test_preserve_consumers_ignore_pending` |

## E. Coverage

| # | Probe | Expected | Test name |
|---|---|---|---|
| E1 | `credited` hides an uncovered word: event span longer than `max_atomic_excerpt_units` (draft credits only when atomic) | Not atomic -> not credited -> `words_uncovered` / needs_review (fail closed). A short folded span that also covers a neighbouring real word ("thành một") must not credit the neighbour: credited span equals the folded item's span exactly | `test_fold_credit_never_wider_than_folded_span` |
| E2 | Event span `[a,b)` folded and credited, but a bound requirement elsewhere used to cover the same words | Coverage verdict equals the unfolded verdict exactly (Hypothesis, C11); `credited` does not change the count of covered words by more than the span length | `test_fold_coverage_verdict_unchanged` |
| E3 | A fold that would turn a `words_uncovered` run into covered: unfolded ledger was needs_review for an unrelated word | Verdict still needs_review; the fold never repairs another uncovered word | `test_fold_does_not_repair_other_uncovered_words` |
| E4 | Respan negative: original span credited so "Đổi" is covered by credit, not by a requirement | The word "Đổi" is credited only when atomic; if not, uncovered and review | `test_respan_credit_conditions` |
| E5 | `non_visual` covers nothing (`contracts/REQUIREMENT_PLANNER.md:53`); fold does not convert to `non_visual` | Grep: no `non_visual` use in the fold | covered by A6 scan |

## F. Failures and degenerate ledgers

| # | Probe | Expected | Test name |
|---|---|---|---|
| F1 | Every item is an edit-verb event (ledger of 1 to N events, all foldable) | Draft: `len(dropped) >= len(requirements)` -> no fold, ledger unchanged. Also: events + a negative that re-spans (kept item exists after the fold). Never an empty ledger | `test_fold_never_empties_the_ledger` |
| F2 | Empty prompt, one-word prompt, whitespace only (coverage total 0) | No exception; `folded_fragments == ()` and omitted | `test_fold_empty_and_one_word_prompt` |
| F3 | `binding_*` refusals, fan-out refusals, `text_unbound` issues | Win over the fold; a refused reply is never rescued by folding the offending item | `test_binding_refusal_wins_over_fold` |
| F4 | Planner reply with duplicate or overlapping events and more than `MAX_LEDGER_REQUIREMENTS` after the fold | `folded_fragments` `max_length` equals the requirement limit; 512-fold probe passes; one over refuses cleanly | `test_folded_fragments_max_length` |
| F5 | Serialization: `FoldedFragment` with `kept_*` only for re-span; `end <= start`; `kept` outside `[start,end)`; unknown reason; extra fields | `ValueError`/validation error (model is `LedgerModel` with extra forbidden); v1 and v2 legacy ledgers with `folded_fragments` are refused (`v1_fields` set excludes it) | `test_folded_fragment_validation_and_legacy_refusal` |
| F6 | `test_json_depth` and wire schema | Ledger JSON depth stays within limit; `planner_wire_schema.py` unchanged (no wire change in this task) | existing `test_json_depth` + `test_planner_wire_schema_unchanged_by_fold` |
| F7 | No profile key can influence the fold | Mutate every profile's planner block; fold result byte-identical; `test_config_key_effect` unchanged | `test_fold_independent_of_profile` |
| F8 | Configuration audit rows | Q4 "no switch": the three change kinds are `protocol-bound`; `edit_instruction` is a typed call argument, not a profile key; reason recorded | audit table in the task file |
| F9 | Mutants (3 to 10, focused tests only): drop each clause of the E predicate (`provider_authored`, `change in kinds`, `explicit_dependencies`, `not requested_edit`, `not contained`, `occupied == 1`, `referenced`), flip `==` to `<=` in the all-dropped guard, drop `exclude_ids` in `assemble_audit_plan`, drop the `edit_ids` condition in `pending_recheck_ids` | Each mutant killed by a named test above | mutation log in the task file |

## Priorities for the implementer (attempt 1)

1. B10/B11: decide, with the user if it needs a product call, whether event folding may drop a content-bearing action. Today only the job-kind gate (`edit_instruction`, all callers `False`) protects it.
2. B2, B8, D6: Q2A and Q1A rules are not kind-scoped; add kind guards or pin the behaviour.
3. D2, D3, D8: pending needs one helper and parity across `assemble_audit_plan` and reconcile; B6 proves "pending never attested".
4. C5, C6, C7: job-kind spoofing and replay rebuild.
5. C11 and E2 as Hypothesis properties (`ci` derandomized, `explore` for reviewers).

`not_run`: every probe above (read-only task, nothing executed). Evidence class: code inspection (`requirement_ledger.py` diff, `requirement_reconciliation.py:117-292`, `observation_audit.py:606-725`, scout report).
