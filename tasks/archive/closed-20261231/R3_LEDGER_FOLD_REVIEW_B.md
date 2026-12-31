> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R-LEDGER-FOLD-B: independent review 2 of T-LEDGER-FOLD attempts 1+2 (commit 618c9940, base 312391f9)

Reviewer: Sonnet 5.5 (fresh, read-only on code). R-IDs R-261, R-236, R-259.

## Step 0

Unknowns:
1. Can a caller of the generic correction-jobs submit route set `edit_job` on a generation job, or does the marker widen edit permissions?
2. Does the event-flag reuse of `requested_edit` reach the ledger `requested_edit`, `ChangeKindGate` or digests on any path (binding, repair, replay, merged route)?
3. Do the fold / re-span handle multilingual shapes (no-space scripts, RTL, NFC/NFD, mixed scripts) without wrongly dropping a real negative/count/action?
4. What if a real model sets no V22 flag, a wrong flag, or flags more than one event? (replay flags are SIMULATED)
5. Do the 6 reconcile recompute sites + assemble_audit_plan + post-edit verifier agree on "pending re-check"; can pending be attested from the source?

Plan (finish line = all items below have a verdict in the coverage table):
1. Read the source diff (ledger, reconciliation, planner, merged repair, contracts, observation_audit, edit_e2e).
2. Probe each pre-mortem class in `R3_LEDGER_FOLD_PREMORTEM.md`; note which have tracked tests.
3. Run the brief's test sets once through test_slot.py (-n 2), Hypothesis `explore` hunts.
4. Own probes on multilingual shapes and on flag-absent/wrong-flag planner replies (scratch under `.tmp/review-b/`).
5. At most 3 mutants on the riskiest lines; judge the 7 PM-pending decisions; write findings.

## Checks run (once, on commit 618c9940 bytes; all through test_slot.py, -n 2)

- Brief sets (fold x3, config_key_effect, evidence_hash_scopes, json_depth, digest pins, clarification contract, requirement_*, observation_*, audit_service*, merged_vlm_*, planner_*, removal_*): `2935 passed, 1 skipped` (the skip: pinned research converter unavailable). Log `.tmp/review-b/run1.log`.
- Hypothesis `--hypothesis-profile=explore` on the three fold files: `89 passed`.
- Configs sweep (368 files) and 3 mutants: see "Pending results" at the end.
- Ruff/mypy: not rerun (decision 111/120: author ran them once; no concrete suspicion). Probes: `.tmp/review-b/probe_ml*.py` (scratch, removed before handoff).

## Findings (P0-P3; none P0/P1)

**F1 - P2 (reproduced at ledger level, downstream reasoned; gated on a planner error).** The Q2A re-span throws away every non-entity word of a flagged negative, including an exception clause, so the audited requirement says the opposite. File `src/image_correction/requirement_ledger.py:2238-2262` (`respanned`, guard `_QUALIFYING_KINDS`). Probe `.tmp/review-b/probe_ml3.py`, edit job, flagged negative + one entity: `Remove everything except the cat` -> negative `the cat`; `Xóa hết ngoại trừ con mèo` -> `con mèo`; `除了猫以外全部删除` -> `猫`; each `coverage trusted`, `requested_edit` kept, change kind `object_remove`. Expected: the exception wording keeps the item unnarrowed (as the pre-fold ledger did) or goes to review. Impact: the audit then reads "the cat must NOT appear"; VIOLATED when the cat is visible; `ChangeKindGate` authorises `object_remove`, so the editor removes the cat the user wanted to keep. Reached only if the planner flags an exception, which V22 text forbids ("do not remove X", exception); the fold turns that model error from an unreadable fragment (review) into a confident inverse. Second reproduced shape: `Replace with a dog` (only the new object inside the negative) -> negative `a dog` (must NOT appear). No structural rule separates "Đổi" from "ngoại trừ" (S27, no word lists), so this is a Q2=A residual the user should know; not a code slip. Minimal fix options: (a) re-span only when the words left over inside the negative are covered by a flagged `edit_command` event or are the item's own verb unit as declared by the planner (needs a planner signal, new wire field), (b) accept and pin with a visible test and tell the user. Tracked test: none (B1/B2 only cover count/attribute/relation/identity).

**F2 - P3 (reproduced).** A wrongly flagged depicted action is dropped silently. `Add a dog catching a ball` with the event `catching` flagged (object_add, deps [dog, ball]) on an edit job: event folded, words credited, coverage verdict equals the unfolded one (`needs_review` both for other words, `trusted` in the Vietnamese shapes). The only guard is the model's flag. Tracked test `test_a_depicted_action_between_two_entities_is_kept_on_an_edit_job` covers the unflagged case only; the wrong-flag case is a residual of decision 561 (Option A). `folded_fragments` records the offsets, so it is not invisible, but nothing re-checks the action post-edit. Fix: none structural; record as accepted residual.

**F3 - P3 (test gap, probes clean).** No tracked test uses a non-Vietnamese or non-Latin prompt, NFC/NFD, zero-width, bidi, astral prefix, cross-segment (C10), empty/one-word (F2) or the 512-limit (F4): pre-mortem A1-A5, A7, C10, F2, F4 and the six-site parity D1 have no test (the Hypothesis property draws from one Latin word list). My probes (zh, ja, ar, he, th, mixed script, fullwidth Latin, NFD vi, ZWSP/ZWJ inside spans, bidi controls, astral prefix) all fold exactly the command event and the verb prefix, keep real negatives with a count or attribute, and match the unfolded coverage verdict. S27 asks for multilingual coverage; add 4-5 table-driven cases (zh, ar, th, NFD) to `test_ledger_fold_classes.py`.

**F4 - P3 (docs contradict code, workflow rule 113).** `contracts/REQUIREMENT_PLANNER.md:3` still says prompt `V21` and "a flag on a non-negative item is a validation error"; `prompts/README.md:20` says `V21`; `contracts/DATA_MODEL.md` has no `edit_job`. The implementer proposed the text and left it to the PM; rule 113 says an attempt may not leave a document that contradicts the code. Fix: PM applies the proposed text at acceptance.

**F5 - P3 (parity gap, off by default).** `src/image_correction/auto_reference_synthesis.py:494-504` (`_preserve_list`) is a second copy of `preservation_goals` and does not know the pending rule: a synthesized edit's preserve list can name a pending count/relation row that `assemble_audit_plan` left out. The bundle verifier uses the same function on both sides, so nothing is refused; effect is only a "keep this" line the edit changes. Fix: pass the plan's pending ids or derive from `preserve_content`.

**F6 - P3 (cosmetic).** A reply the binder refuses (e.g. cross-segment `depends_on`, probe "two lines") still returns a ledger with `folded_fragments` for items it does not hold (n=0 requirements, `needs_review`). Harmless (blocked anyway) but the digest includes offsets of dropped items. Fix: clear `folded` when blocking issues exist.

**F7 - P3 (security, answer to the brief's question).** `edit_job` is accepted by the generic correction-jobs submit route (`correction_jobs_api.py:126`): a caller can mark its own generation-correction job as an edit job. It cannot widen edit permissions (grants stay in `request.policy`, the caller's own; the fold adds no change kind, keeps the re-spanned negative's kind and flag, and needs the planner's flag), and the durable-request equality check (`correction_production.py:1517`) binds the marker. The only effect is less audit for that caller's own job. Still, the "only the Images Edit entry sets it" rule is enforced by an AST test, not by the route. Fix (optional): refuse `edit_job` at the generic route or record it in the receipt. Also the additive field on wire 0.5 has no `DATA_MODEL.md` entry (F4).

**F8 - P3 (unverified, outside this diff).** D9 is neither tested nor listed `not_run` by name: after the replace, the source-SATISFIED mandatory entity row "bát mì" is judged by the post-edit gate (`support_assembly.py:580-586` marks every non-NOT_APPLICABLE row `mandatory=True, applicable=True`) next to the flagged negative of the same object. I found no code that exempts the removed thing's entity row. The same pair existed in edit9 before this change, so it is not a regression, but it decides whether demo 2 can be attested. Do a CPU replay of the result gate on the folded EDIT10 ledger before the paid run.

**F9 - P3 (`not_run`).** Prompt V22 condenses two rules without a live A/B: "(any language/format)" -> "(any language)" and the `none` clarification gloss "nothing can be carried out" removed (`requirement_planner.py:1800-1829`). Live effect on Qwen 2B / Haiku is `not_run`; the replay flags every event row (`flag_events`), which is more than the V22 text asks, and unflagged V21-shaped replies leave EDIT10 blocked on "thành" (fail-closed, tested by `test_the_job_marker_without_the_event_flag_folds_no_event`). Whether a real model flags the connector "thành" (not the verb) is unknown.

## Judgement of the 7 PM-pending decisions (0.14)

1. Reuse `requested_edit` on events: accept. Verified at `requirement_ledger.py:1372-1373`: an event's flag becomes `edit_command` and never `requested_edit`; every other reader (`carrier_role`, `ChangeKindGate`, equivalence judge, `audit_service.py:271`) reads the ledger requirement, so none sees it; the 3 raw-payload readers (`:1283,1292,1849`) ignore the flag for events. Name overload noted.
2. V22 text/budget: accept with F9.
3. `edit_job` marker: accept with F7/F4.
4. Required strict bools: accept (`MergedStep` refuses generate + True).
5. Repair hold: accept; pending RB1 result for the containment-vs-overlap line.
6. Doc edit outside the task file (`prompts/vlm/requirement-planner.md`): accept (a test pins the heading); other docs per F4.
7. `requested_edit_not_negative` label kept: accept (stored capture label).

## Pre-mortem coverage (tracked test = T, probed by me = P, none = -)

A1 NFC/NFD - / P clean; A2 zero-width - / P clean; A3 no-space scripts - / P clean; A4 RTL/bidi - / P clean; A5 grapheme: binder refuses, respan uses bound entity spans / reasoned; A6 word list T (AST scan); A7 astral - / P clean; B1 real negative T partly / F1; B2 qualifier T (count, attribute, relation, identity) but exception wording F1; B3 two entities T; B4 count untouched T (property); B5 pending count T; B6 never attested from source T (answer set) + reasoned; B7 T; B8 negative never pending T; B9 pending still verified post-edit: answer set T, gate path `not_run`; B10/B11 re-pinned T, wrong flag F2; C1-C4 T; C5 byte-identical generation ledgers T (3 digests, also with flags); C6 AST callers T; C7 reviewed replay: independent proposal, fold off (reasoned, clean); C8 T; C9 T; C10 per-segment - (code uses `segment.index`); D1 six sites: one `reconcile_audit_plan` entry, reasoned, no direct T; D2 T; D3 stored old plan: `not_run`, reasoned (no pending row => old rule); D4 AuditPlan validator has no preserve-equality rule (read) clean; D5-D7 T; D8 T (answer set); D9 F8; D10 sha includes `folded_fragments` T; D11 F5; E1-E4 T/property; F1 T; F2 -; F3 T partly; F4 -; F5 T; F6-F9 T.

## Mutants (3, scratch copy, the three fold test files, `-x`; first attempt was invalid: my copy lacked `tests/` helper modules, rerun after fixing it)

| Mutant | Line | Result |
|---|---|---|
| RB1 repair hold: first-reply flagged span test changed from containment to overlap | `requirement_ledger.py:2024` | **SURVIVED** (89 passed) |
| RB2 credit a dropped span even above the atomic limit | `:2290` | **SURVIVED** (89 passed); probably equivalent for events (a span over `max_atomic_excerpt_units` is refused at binding, so it never reaches the fold), not proven |
| RB3 re-span ignores the declared dependency | `:2249` | KILLED (`test_a_negative_that_does_not_match_the_shape_keeps_its_span`) |

**F10 - P3 (test gap).** RB1 survives: no test separates a repaired fold that lies inside a first-reply flagged event span from one that only overlaps it, so `repair_raises_edit_command` is not pinned on its containment rule (a repair that widens or shifts the flagged span would pass the hold). Add a test with a repaired event span overlapping but not inside the first reply's flagged span; expect `repair_raised_edit_flag`.

## Pending results

- Configs sweep (368 files, `.tmp/review-b/run3.log`): still running (about 27% when last read, shared machine); `not_run` for the remainder. No failure seen in the part that ran (progress dots only).
- My small probe scripts (`probe_ml*.py`, plain CPU Python, no pytest) ran outside the slot limiter; every pytest and mutant run went through it.

Clean dimensions: Hypothesis `explore` (89), coverage verdict parity (`credited`), empty/all-folded guard (`len(dropped) >= len(requirements)`), duplicate-span keys, `referenced` guard, strict-bool refusal, request-marker bytes (omitted while None; round trip; `model_dump` carries it to the child request and `_planning_request`), V22 byte budget (15 profiles, `test_planner_wf_fix`), no new profile key.
