# T-LEDGER-FOLD: non-observable ledger fragments block every edit audit

Kind: bugfix (high-risk: requirement binding and validation). R-IDs: R-261, R-236, R-259.

## User words

- Demo 2 goal (decisions 525, 545): the registered edit job edit-vn-02, prompt verbatim "Đổi bát mì trên bàn thành một bát phở bò.", must produce an attested edit automatically (R-261: fully automatic, unverifiable results never pass).
- S27 (memory multilingual-no-rule-growth): "many languages; no per-language spelling/negation rules, prefer model-based".
- S01: "ko dc assumption j cả nha nếu ko rõ thì bắt buộc hỏi tui nha" (never relax a gate without the user).

## Evidence (PM + scout, 2026-11-04)

- Run `runs/r3-smoke517-edit10/smoke517-edit10/edit-vn-02/` (ROOT checkout `D:/Project_github/Enhance_Diffusion_model_pipeline`), Haiku planner + Haiku audit (decision 555). Ended `planning_requires_review`: `observation_unresolved` + `observation_dependency_conflict`.
- Scout report (read it first): `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/scout-demo2-audit/report.md`. Ledger of 7: negative "Đổi bát mì" (requested_edit) -> NOT_APPLICABLE; event "thành" -> NOT_APPLICABLE; count "một" (depends_on "một bát phở bò") -> SATISFIED while its dependency is VIOLATED. The audit and the edit proposal for the real target were sound; only reconciliation blocked. Edit9 had the same fragment classes (8 requirements).
- Reply texts: `<job>/correction/vlm/observations-01-*.txt`, `edit_proposals-02-*.txt`; not linked from `runs/corrections/*/planning_evidence`.

## Scope

Fix the class: requirements with no independent visual content (a count span inside its entity's span, an edit-verb event, a requested-edit mis-typed as `negative`) must not reach the observation audit as stand-alone requirements, OR the audit/reconciliation must judge them through their dependency, without loosening the "no guess" invariant (P5) or the dependency rule. Choose and justify in Step 0 (scout: preferred = fold upstream in planner/ledger normalisation; alternative = `depends_on` in observation rows + deterministic cascade). Language-neutral only (spans, kinds, `depends_on`, `requested_edit`), no keyword or per-language lists. Optional: bind the audit reply paths into planning_evidence (config-gated).

Out of scope: the 1A tasks (worktree `r3-vlm-gaps-1a`), relaxing any gate, prompt changes without a new revision id.

## Step 0

Status: read-only so far (nothing run, nothing changed except this section). Waiting for the PM's go.

### 0.1 Findings that change the scout's plan (source-verified, code read)

1. **Counts are first-class downstream.** `application_count(requirement.text)` (`observation_audit.py:295-310`), `add_counts`, `count_removal` and the count route read `count` rows. Decisions 309/316 (`config.py:7251-7254`): a count is attested only by the qualified count route, a negative is never exempted (F1). Dropping a count row from the ledger (the scout's fold (a)) would leave "three apples" judged by the entity row alone, i.e. a 2B/Haiku VLM attesting a count. Not a fold I can choose alone (Q1).
2. **Containment is shape-fragile.** edit10: count "một" [26:29] lies inside entity "một bát phở bò" [26:40]. edit9: count "một" [26:29] and entity "bát phở bò" [30:40] are adjacent, not nested. A containment rule fixes one run and not the other.
3. **A dropped word is an uncovered word.** `assess_coverage` (`requirement_ledger.py:2010-2066`) counts only bound atomic spans; `non_visual` covers nothing (`contracts/REQUIREMENT_PLANNER.md:53`). Removing the event "thành" without crediting its span gives `words_uncovered` and a `needs_review` ledger (dev profile blocks at run 1). Precedent for a span that covers words but binds no requirement: `credited` (`requirement_ledger.py:2013-2048`, ambiguous present text). A fold must use it, not change the planner payload or prompt.
4. **Reconciliation runs on `(ledger, plan)` in 6 places** (`audit_service.py:1185`, `correction_gate.py:632,934,1057,1400`, `correction_review_operator.py:2379,3578`, `automatic_placement.py:1283`). Any reconcile-side rule must be a function of ledger + plan only, and `assemble_audit_plan` (`observation_audit.py:733-740`, `unresolved` -> REVIEW) must agree with it.
5. **The same fragments reach the post-edit verifier.** `observation_verify._answers_for` (`:108-115`) offers NOT_APPLICABLE only for T-PLACE-NA rows (profile `not_applicable_kinds`, never negative/count). An ordinary edit's verifier gets "satisfied / violated / cannot tell" on "thành", so it would answer `cannot tell` -> UNVERIFIABLE -> review. Fixing reconciliation alone moves the block to the verifier. Only keeping the fragment out of the ledger reaches an attested edit without relaxing a gate.
6. **Next block after reconciliation (not yet probed).** edit10 would have violated = {r6 "một bát phở bò", change_kind object_add} (plus r0 negative, change_kind object_replace, if r0 is judged). `authorize_change` (`change_kinds.py:271-277`) refuses two kinds on one edit (`change_kind_binding_ambiguous`). Whether the edits are split per requirement is unknown to me.

### 0.2 Unknowns / failure modes

- U1: after reconciliation passes, does AuditPlan validation + change-kind authorisation pass for the replace shape (r0 object_replace + r6 object_add)? Probe: replay the two stored replies (`observations-01-*.txt`, `edit_proposals-02-*.txt`) through `assemble_audit_plan` -> `AuditPlan.validate_payload` -> `reconcile_audit_plan`, offline CPU, no model call.
- U2: is `change_kind` on items edit-only in planner V21, or also set on generation prompts? It is the only structural discriminator between an edit-verb event ("thành") and a real event ("the dog catches the ball"). I have not read the V21 text (grep for `V21` in `prompts/README.md`, `contracts/`, `src/` found no literal; locate the revision id first).
- U3: the planner's shape varies per run (7 vs 8 items, spans differ), so every rule must be tested on generated shapes, not only the two stored ones.
- U4: adding an optional ledger field changes ledger bytes only if non-empty (`exclude_if`, as `change_kind`); digest-pin suites must stay green with unchanged profiles.
- U5: the post-edit verifier path with the folded ledger (Finding 5) is not run here; it needs the GPU/paid run later (`not_run`).

### 0.3 Questions (ranked)

1. **PRODUCT DECISION (user, S01): the count fragment r5 "một" (depends_on the entity, SATISFIED while the entity is VIOLATED).** Options: (a) keep the count row, no fold, and let reconciliation accept a SATISFIED dependent whose dependency is VIOLATED *and slated for edit* as "pending re-verification" (refines the dependency rule; the count stays in the ledger and is re-judged after the edit by the count route); (b) fold it upstream (loses count-route coverage, contradicts 309); (c) keep it blocking. My proposal: (a), but it loosens the dependency rule, so I will not code it without the user's yes. Until answered I implement only the parts below that loosen nothing.
2. **PRODUCT DECISION (user): the requested_edit negative r0 "Đổi bát mì" (verb prefix, NOT_APPLICABLE).** Proposal: deterministic re-span to its sole contained dependency entity ("bát mì" [4:10]; the edit9 form, "must NOT appear: bát mì" -> VIOLATED while the bowl is visible). Needs "yes", because it changes a negative's text and F1 says negatives are never exempted; this makes it audited, not exempted.
3. Optional: bind the audit reply paths into `planning_evidence`? Proposal: defer to a separate task (it touches the evidence manifest and needs a config switch plus override/refusal tests).
4. Is no profile switch acceptable for the event fold (structural ledger normalisation, like the existing binding rules)? Proposal: yes. A switch means editing 15 profiles and the digest pins for no behaviour choice.
5. May the PM run the U1 offline replay now, before the go? It reads stored replies only.

### 0.4 Chosen design

Fold upstream for the one class that is provably carrier-less, leave the audit and the reconciliation rules untouched, and ask the user for the other two. Not "both": a `depends_on` cascade in the audit prompt/`parse_observations` forces a dependent VIOLATED, which puts it in the edit set with a second change kind (Finding 6) and needs a new prompt revision; a reconcile-side tolerance of NOT_APPLICABLE is the P5 loosening the task forbids.

- **E (edit-verb event, no user decision):** in `_resolve_planner_reply`, after binding validation, an item is folded only if ALL hold: provider-authored; `kind == event`; `change_kind in {object_add, object_remove, object_replace}`; declared (explicit) non-empty `depends_on`; no bound entity span lies inside its own span; its span is not equal to another bound item's span. A folded item leaves `bound` and its span goes to `credited` (coverage unchanged). Its id is recorded in a new optional ledger field `folded_fragments` (kind, span, reason code), omitted when empty, so nothing disappears silently and old ledger bytes are unchanged. Language-neutral: only kinds, change kinds, spans, `depends_on`.
- **N (negative re-span) and C (count): implemented only after Q1/Q2 answers.** N: a `requested_edit` negative with exactly one contained dependency entity is re-spanned to that entity's span (same kind, flags and change kind).
- **Fail-closed allowlist invariant:** a fragment leaves the audited ledger only if it matches the allowlist above exactly; any miss (ambiguity, no `depends_on`, contained entity, equal span, other kind, null change kind) keeps it as a normal requirement. Every folded word stays covered. A fold never changes the kind, text or status of any remaining requirement, never adds an edit permission, and never removes a requirement that is in `edit_requirement_ids`. Property: for any generated planner reply, `fold(ledger)` has no folded item that was an entity, count, attribute, identity, negative or relation, and its coverage verdict equals the unfolded one.

### 0.5 Shape catalogue (tests)

edit10 (verbatim, prompt "Đổi bát mì trên bàn thành một bát phở bò." 7 items, ledger sha 4bc9e013...): r0 negative "Đổi bát mì" [0:10] requested_edit, object_replace, deps [bát mì]; r1 entity "bát mì" [4:10] object_replace; r2 relation "trên bàn" [11:19] layout, deps [bát mì, bàn]; r3 entity "bàn" [16:19] layout; r4 event "thành" [20:25] object_replace, deps [bát mì, phở] (`explicit_no_inference`); r5 count "một" [26:29] count, deps [phở]; r6 entity "một bát phở bò" [26:40] object_add. Expected after E: 6 items (r4 folded), same coverage.
edit9 (verbatim, 8 items, ledger sha 8b9a9dd8...): event "Đổi" [0:3] object_replace deps [bát mì]; entity "bát mì" [4:10]; negative "bát mì" [4:10] requested_edit object_replace; relation "trên" [11:15] layout; entity "bàn" [16:19]; event "thành" [20:25] object_replace deps [phở]; count "một" [26:29] deps [phở]; entity "bát phở bò" [30:40] object_add. Expected after E: events "Đổi" and "thành" folded, 6 items.
Generated: genuine event with no change kind or with `pose` (kept); event with object_replace but a contained entity (kept); event without declared `depends_on` (kept); event equal-span with an entity (kept); event with `change_kind` null (kept); count/negative/relation/attribute/identity with object_* kinds (kept); duplicate event spans; folded span overlapping another item; Unicode-normalisation/NFC-NFD variants of the same words; Vietnamese, Chinese (no spaces), Arabic RTL, Latin; empty/one-word prompt (coverage total 0); all items folded (ledger stays non-empty or becomes review); fan-out/`binding_*` refusals still win over the fold.

### 0.6 Files

Edit: `requirement_ledger.py` (fold + optional field), `requirement_planner.py` only if the attempt detail/trace needs the folded index, `docs` (`contracts/REQUIREMENT_PLANNER.md`, `prompts/README.md`: no prompt change, no new revision id), tests. No prompt change, no profile change, no digest pin change expected. **FLUX-hashed / evidence-manifest lists that name `requirement_ledger.py` and `requirement_planner.py`:** `flux2_private_http.py:411,430-431`, `gemini_reference_smoke.py:402,450-451`, `images_edit_served_evidence.py:433,453-454`, `qwen21_qualification.py:526,546-547` (scout lines; I verified only `flux2_private_http.py`: `requirement_ledger.py:430`, `requirement_planner.py:431`, `requirement_reconciliation.py:432`, `observation_audit.py:411`). Touching `requirement_ledger.py` changes the FLUX source hash, so FLUX requal and the evidence manifests are affected; `observation_audit.py` and `requirement_reconciliation.py` stay untouched under this design (except if Q1(a) is approved).

### 0.7 Configuration impact

None for E (structural normalisation, no deployment choice; the change-kind set is protocol-bound, a subset of `ChangeKind`, the same class as `ALLOWED_NEGATIVE_CHANGE_KINDS`). Retained literals: the three kinds `protocol-bound`. No profile, no digest pin, no refusal test needed; instead tests prove that a profile cannot influence the fold. If Q4 is answered "switch": `requirement_planner.fold_edit_verb_events: bool`, value `true` in all 15 committed profiles, override + refusal tests, digest pins refreshed.

### 0.8 Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Reconcile rules and who calls them | `requirement_reconciliation.py:117-246`; grep of `reconcile_audit_plan` | raw | P5 at `:160-164`, dependency rule `:165-169`; 6 recompute sites | source-verified |
| Audit prompt V02, answers table, NA wording | `observation_audit.py:87-151, 414-435, 492-520, 666-780` | raw | NA offered for any kind; `unresolved` -> REVIEW | source-verified |
| Ledger normalisation, coverage, credited spans | `requirement_ledger.py:1159-1491, 1947-2170` | raw | words need bound atomic spans or `credited`; `non_visual` covers nothing | source-verified |
| Change-kind authority | `change_kinds.py:200-298` | raw | one kind per edit; negatives need `requested_edit` + remove/replace | source-verified |
| NA / negative / count exemptions already decided | `config.py:7225-7255`; `observation_verify.py:103-115, 684-704` | raw | decisions 502, 309, 316, F1: negative/count never exempted | source-verified |
| Gates P4/P5 | `docs/note/N068-blocking-gates-inventory.md:45-46` | raw | trusted-ledger invariants, "no guess" | documented |
| Real shapes | `runs/corrections/smoke517-edit{9,10}-edit-vn-02/planning_evidence-*.blob`; scout report | raw | see 0.5 | experiment (stored run) |
| Planner V21 text, `change_kind` on generation prompts | `contracts/REQUIREMENT_PLANNER.md`, `prompts/README.md` | partial (grep) | not fully read; revision id not located | assumption until read (U2) |

### 0.10 Steps after the go (two lines each)

1. U2 read (source): `change_kind` is a required wire field on every planner item for every prompt (`planner_wire_schema.py:94,113`); V21 (`REQUIREMENT_LEDGER_V21`, `requirement_planner.py:1763-1808`) gives no edit/generation signal and defines "event = action". `source_image` is not a job-kind signal (correction always passes it). So design E can fire on a generation ledger (e.g. event "holding" tagged `object_add`) and silently drop a real check. Code for E is on hold.
2. U1 replay (`.tmp/ledger-fold/replay_u1.py`, CPU, no model call, worktree import origin asserted): A stored ledger -> `needs_review (observation_unresolved, observation_dependency_conflict)`, identical to the run. B event folded -> same two codes (r0 NOT_APPLICABLE, r5 conflict): E alone does not unblock edit-vn-02. C hypothetical (E + r0 answered violated + count row dropped) -> `edit`, two per-requirement edits, both allowed by `ChangeKindGate.decide` (negative object_replace/replace; entity object_add/replace); no `change_kind_binding_ambiguous` (one edit per requirement, `observation_audit.py:895-907`). Not checked: the other `AuditPlan` validators (needs a full validation context) and the overlap of the two edits on one target.

### 0.11 Progress after user answers (1A 2A, decision 559) - state for resuming

- PM GO: Q1=A (reconcile: SATISFIED dependent whose every non-SATISFIED dependency is VIOLATED and in `edit_requirement_ids` is pending re-check; shared helper imported by `assemble_audit_plan` so preserve goals skip it), Q2=A (re-span `requested_edit` negative that contains exactly one dependency entity to that entity's span), E with required keyword `edit_instruction: bool` on `ledger_from_planner_payload` (no default), fold only when True.
- Finding (callers): none of the 5 callers can know the job kind. `CorrectionRequest` has no job-kind field (`contracts.py:307-396`); the edit driver (`edit_e2e_service.py:300`) builds the same request as generate-then-correct; `correction_production.py:1553` plans both. So all 5 callers (`requirement_planner.py:1319,2107`, `prompt_enhancement.py:706`, `reviewed_ledger.py:1141`, `vlm_diagnostic.py:1620`) pass `edit_instruction=False` and E/Q2 stay OFF in production until a typed marker exists (wire change = a decision for the user). Q1A is not gated.
- Design choices: Q2 re-span requires exactly one dependency (explicit, or inferred when none declared) and it must be an entity strictly inside the span; skip when the re-spanned key already exists; re-spanned item carries no explicit dependency (the edit9 form). Original span goes to `credited` when atomic so coverage is unchanged. New optional ledger field `folded_fragments` (offsets only, no text; omitted while empty so old digests keep bytes; it is in `sha256`). Never fold if it would leave zero requirements.
- Helpers for the full CPU replay (PM addendum): `tests/unit/test_removal_change_kinds.py` has `build`, `gate`, `plan` (full `AuditPlan.validate_payload` with a real `AuditPlanValidationContext`); next stages to replay: `support_assembly`, edit-request assembly in `correction_pipeline` (to be located).
- Existing test: `test_removal_change_kinds.py:146` shows an `event` typed removal with `object_remove` is a real edit carrier in v2 payloads (no declared `depends_on`); E excludes it (needs declared deps and no contained entity).

### 0.12 Implementation state and full CPU replay (2026-11-04, after the go)

- Done: fold + `FoldedFragment` + `folded_fragments` (requirement_ledger.py), `pending_recheck_ids` (requirement_reconciliation.py) used by reconcile and `assemble_audit_plan` (`exclude_ids`), required keyword `edit_instruction` fanned out to 5 production callers (all `False`) and ~35 test call sites. New guard found while reading `_ledger`: an item another item declares a dependency on is never dropped or re-spanned (`referenced` set); the planner payload only allows entity binding targets, so it is defence in depth, unit-tested on the bound items directly.
- Fold-off digests equal the pre-change ones for EDIT10, EDIT9, GENERATION (`golden.py`: `1456a460...`, `6f602813...`, `56a59fcc...`), pinned in `tests/unit/test_ledger_fold.py`.
- Full CPU replay (`.tmp/ledger-fold/replay_full.py`, stages: fold ledger -> parse_observations -> parse_edit_proposals -> assemble_audit_plan -> `AuditPlan.validate_payload` (default `CorrectionPolicy`, change-kind gate with every target grant) -> reconcile_audit_plan -> ReviewedPlanReplay -> SupportAssemblyRequest (frozen SAM preview double, plural approval) -> `assemble_correction_pipeline_input` -> `EditRequest`, `_request_binding_problem`): EDIT10 and EDIT9 both reach `support_status ready`, edit request formed, binding problem `None`, reconcile `edit`. Blocks hit on the way: none after the fold. Two edits (object_replace on the folded negative, object_add on the pho entity) share one `region_target_0`; the count `một` is pending re-check (left out of preserve). Only intermediate stop was my harness (selection `all` needs a frozen preview: `sam_frozen_preview_missing`), fixed by building the preview like `test_support_preview.frozen_request`.
- SIMULATED (not stored model output): the answer of the re-spanned negative ("present"), its edit proposal, edit9's audit answers (edit9 stored a single legacy `audit_plan` reply). Stored edit10 answers and the stored pho proposal are real.
- Production effect: E and Q2 are OFF in production (all 5 callers pass `False`: no caller knows the job kind); Q1A is on everywhere. So the live demo-2 edit still ends in review until a typed job-kind marker reaches the ledger builder (needs a user decision: wire change).

### 0.13 Pre-mortem classes, checks, mutants, audit (2026-11-04, attempt 1)

**Classes closed (tests in `tests/unit/test_ledger_fold_classes.py`, plus `test_ledger_fold.py`):**

| Probe | Class and fix | Test |
|---|---|---|
| B10/B11 | **Not closable structurally; product choice needed.** An event between two entities with a declared binding to both has the same structure as demo-2 "thành" (EDIT10): a content-bearing action ("add a dog catching a ball") is dropped on an edit job, its words stay covered, the generation job keeps it. Narrowed as far as structure allows: the event must overlap no entity at all (was: contain none), so "catching a ball" (overlaps the entity) is kept. Pinned with a visible comment. Safe today only because every caller passes `edit_instruction=False` | `test_a_content_bearing_action_between_two_entities_is_dropped_on_an_edit_job_only`, `test_event_overlapping_an_entity_is_kept_on_an_edit_job`, `test_event_contained_by_or_equal_to_an_entity_is_kept_on_an_edit_job` |
| B2 | Q2A respan refused when a count/attribute/relation/identity item lies inside the negative's span (`_QUALIFYING_KINDS`, protocol-bound) | `test_a_negative_holding_a_qualifier_keeps_its_span`, `..._without_a_qualifier_is_narrowed`, `..._another_segment_...` |
| B8 | Pending never applies to a NEGATIVE (fixed in `pending_recheck_ids`) | `test_a_negative_is_never_pending`, `test_a_satisfied_negative_over_a_violated_slated_dependency_is_still_a_conflict` |
| D6/D5 | Pending is a fixed point (transitive); cycles/self-dependency terminate and are never pending without a seed | `test_pending_is_transitive_...`, `test_a_chain_member_with_another_unclear_dependency_is_not_pending`, `test_cycles_and_self_dependencies_...` |
| D7 | `statuses.get`: a missing status is unresolved, no `KeyError` | `test_a_missing_status_is_unresolved_never_a_key_error` |
| D2/B6 | Assembly and reconciliation use the one `pending_recheck_ids`; Hypothesis agreement property (`test_ledger_fold.py`); preserve list omits exactly the pending rows; violated-and-not-slated is review on both sides; post-edit answer set for a count has no not-applicable answer. Full post-edit verifier path with the folded ledger: `not_run` (needs a candidate image / paid or GPU model) | `test_assembly_preserves_exactly_...`, `test_violated_with_no_edit_is_review_on_both_sides`, `test_a_pending_count_is_re_judged_after_the_edit_and_never_not_applicable` |
| F5 | `FoldedFragment` validator now also pins the kind to the reason (a defect my probe found: a negative-kind event fold validated) | `test_a_folded_fragment_must_match_its_reason` |
| A/C | No word list inside `fold_edit_fragments` (AST scan); every production caller passes a literal `False` (AST scan, so a caller flipping it must change the test); the conflict code string lives only in `requirement_reconciliation.py`; truthy objects/ints/str/bytes refused for `edit_instruction` | `test_the_fold_module_holds_no_word_list`, `test_every_caller_passes_a_literal_false_...`, `test_only_the_reconciliation_module_names_the_conflict_code`, `test_numpy_style_and_integer_flags_are_refused` |

Not covered (reported, not claimed): D3 (old stored plan re-reconciled at `correction_gate.py:934,1400`): unchanged rule for plans without a pending row, `not_run` as an explicit test; C5/C7 (job-kind spoofing, replay rebuild): moot while all callers pass `False`.

**Checks (once each, on the final bytes unless noted):**

- Ruff `check` on `src/image_correction` and the new tests: pass. Ruff `format --check` on all 39 changed/new files: `39 files already formatted`. mypy on `src/image_correction` + the two new test files: `Success: no issues found in 458 source files`.
- Focused: `test_ledger_fold.py` + `test_ledger_fold_classes.py`: 56 passed (Hypothesis `ci` profile). Earlier `explore` run of the invariant property, 2000 examples: pass (before this round's edits; not repeated, `not_run`).
- Broad run (146 + 363-file lists, 29423 passed, 47 skipped, 2 failed), run before the last edits to `pending_recheck_ids` and the fold: the 2 failures are unrelated: `test_generation_correction_lifecycle.py::...[auto-cancel-always-False]` is a timing race (passes alone: 159 passed on rerun) and `test_claude_usd_budget.py::test_the_status_script_prints_amounts_only` is date-dependent (the budget fixture is for month 2026-10, `usd_report` reads the real current month, today is 2026-11-04: `0.000000 != 1.000000`). Focused rerun on the final bytes (146 test files importing the changed modules): stopped at 98% by the background time limit (machine shared with other agents), exactly one `F`, at about 11% (alphabetical position of `test_claude_usd_budget.py`, so the same date-dependent test; the failure name was not captured because the run was killed before the summary). The last ~2% of those files did not run on the final bytes: `not_run`.
- Replay on the final bytes (`replay_full.py`): EDIT10 and EDIT9 both still reach `edit_request True`, `request_binding_problem None`, reconcile `edit`.

**Mutants (10, scratch copy, focused tests, `-x`; all KILLED):** M1 event may overlap an entity; M2 event needs no declared binding; M4 any change kind is a verb; M7 dropped words not credited; M10 pending ignores the edit set; M12 reconcile ignores pending; M13 assembly keeps the pending count in preserve; M14 negative narrowed past a qualifier; M15 negative may be pending; M16 pending not transitive. None survived; none replay older mutants because the target changed.

**Configuration audit:**

| Item | Class | Config / test |
|---|---|---|
| `edit_instruction: bool` on `ledger_from_planner_payload` | typed argument, no default, refused unless `bool` | `test_the_job_kind_keyword_is_required_and_must_be_a_bool`, `test_numpy_style_and_integer_flags_are_refused` |
| Five callers pass literal `False` | reported gap: no caller can know the job kind; E and Q2 are OFF in production | AST scan test; needs a typed job-kind marker (user decision) |
| `_EDIT_VERB_CHANGE_KINDS` (object_add/remove/replace) | protocol-bound subset of `ChangeKind` | `test_no_profile_value_reaches_the_fold` |
| `_QUALIFYING_KINDS` (count/attribute/relation/identity) | protocol-bound | B2 tests |
| Atomic credit limit | `configurable`: the existing `max_atomic_excerpt_units` profile key, reused, no new key | unchanged override/refusal tests of that key |
| Pending rule (Q1A) | structural, no literal; no profile switch (Q4) | reconcile + parity tests |
| `folded_fragments` `max_length=MAX_LEDGER_REQUIREMENTS` | protocol-bound | schema |
| Defects | none open | n/a |

**Not run:** GPU/paid demo; post-edit verifier with a folded ledger on a real candidate; D3 explicit stored-plan test; `explore` Hypothesis rerun on the final bytes; FLUX source-hash lists name `requirement_ledger.py`, `requirement_reconciliation.py`, `observation_audit.py` (`flux2_private_http.py:411,430-432` and three other files), all changed here: FLUX requal and evidence manifests are affected (PM).

### 0.14 Attempt 2 (user 2026-11-05 "Option A nha", decision 561): design, decisions, state

**Brief:** (1) planner prompt V22: a model-chosen flag on an `event` item that is the edit order itself, in the style of `requested_edit` (decision 516); (2) typed edit-job marker on the request contract, set by the Images Edit entry only, passed to the callers of `ledger_from_planner_payload`; (3) E folds only a flagged event on an edit job that also passes the structural allowlist; Q2A needs only the marker + `requested_edit`; Q1A unchanged; B10/B11 re-pinned closed; (4) V21->V22 regression suites, no paid call; (5) replay of EDIT10/EDIT9 with production flags ON, generation ledgers byte-identical, tests/Ruff/mypy/Hypothesis/3-10 mutants, Configuration audit; docs in this file only.

**PM decisions pending user review (conservative, reversible; each logged as the brief asks):**

1. **The flag REUSES the wire boolean `requested_edit`, allowed on `negative` or `event` items** (no new wire field, wire stays `requirement-planner-wire-v7`, payload `contract_version` "3", schema bytes unchanged). First design was a separate `edit_command` field plus wire v8; dropped because it adds ~34 schema bytes plus ~100 prompt bytes against a 4-byte slot headroom, and the Q1 ruling forbids moving any profile context. Safety of the reuse: at binding, an event's flag becomes `BoundRequirement.edit_command` and is NEVER copied to the ledger requirement's `requested_edit`, so `ChangeKindGate.requested_edit_requirement_ids`, carrier roles, ledger validators, the equivalence judge and every ledger digest are unaffected (test: the flagged and unflagged ledgers serialise identically). Only the edit-fragment fold reads it. Reversible: a later separate field is a wire-v8 change.
2. Prompt `REQUIREMENT_LEDGER_V21` -> `V22`. Flag clause now: "on its negative item and on the event that is the order itself, never on a depicted action, relation or new item ('change X into Y' = flagged negative X, flagged event 'change', normal Y)". Paid for by condensing: "of the image prompt, split in" -> "of", "(its number)" -> "(number)", "from that segment" -> "from it", "(any language/format)" -> "(any language)", the `none` clarification gloss "nothing can be carried out, ", "erase". System text 3720 bytes (V21 3726), headroom 10 bytes on the 15 profiles (was 4); `V19_SYSTEM_BYTES`/`V19_HEADROOM_BYTES` re-pinned. Pinned fragments kept ("Targets must be existing...", "Use contract_version 3. ", the single "Return exactly one JSON object matching OUTPUT_SCHEMA.", "Entity and global items must omit depends_on entirely, even an empty array").
3. Marker: optional field `edit_job: Literal["edit-v1"] | None` on `_CorrectionRequestBase` (so `CorrectionRequest` 0.5 and `CorrectionRequestV06`), default None, omitted from dumps while None (stored requests and digests keep their bytes; test), read through the property `edit_instruction`. The literal carries the version: a different semantics needs a new literal. Only `edit_e2e_service.py` sets it (AST test: no other `CorrectionRequest(...)` call names `edit_job`; `generation_correction.py` does not). `_planning_request` (0.6 -> 0.5) keeps it through `model_dump`. Risk noted: the generic correction-jobs submit route also accepts a request carrying the field; it can only switch the fold on for that caller's own job, and the fold still needs the planner's flag.
4. `RequirementPlanningInvocation.edit_instruction` and `MergedStep.edit_instruction` are required strict bools (no default; a generate step with True is refused); `bind_merged_plan` takes a required keyword.
5. Repair hold: a repair may keep a fold of an event the first reply flagged, never raise one: `repair_raises_edit_command` (a repaired `edit_verb_event` fold outside every first-reply flagged event span) joins `repair_raises_edit_flag` in the planner service (`FirstReplyBindings.flagged_events`) and in `repair_flag_refusal` (merged route, existing `repair_raised_edit_flag` code).
6. Doc edit outside this file (deviation from "docs only here"): `prompts/vlm/requirement-planner.md` heading -> `V22`, the flag sentence and a V22 paragraph, because `test_clarification_contract.py::test_the_prompt_text_asks_for_a_question_only_when_truly_unclear` pins the heading to `PLANNER_PROMPT_REVISION` and the doc must not contradict the code. `prompts/README.md` and `contracts/REQUIREMENT_PLANNER.md` still say V21 (no test pins them): the PM updates them at acceptance (proposed text below).
7. The local code `requested_edit_not_negative` (diagnostic label of `planner_item_flag`) keeps its name: it is a stored/captured protocol label (`planner_failure_capture`), renaming would break stored captures; it now also means "the flag sits on a kind other than negative or event".

**Callers of `ledger_from_planner_payload` / planning invocation and what they pass:**

| Caller | Value | Why |
|---|---|---|
| `requirement_planner.py` planner service | `invocation.edit_instruction` | the request's marker |
| `requirement_planner.bind_merged_plan` | its required `edit_instruction` | from `MergedStep` |
| `merged_vlm_service.py` (the one `bind_merged_plan` call) | `step.edit_instruction` | |
| `merged_vlm_edit.py` `MergedStep(mode="edit")` | `planning.edit_instruction` | generate-then-correct also uses mode edit but its request has no marker -> False |
| `merged_vlm_generation.py` `MergedStep(mode="generate")` | literal `False` | generation never edits |
| `correction_production.py` invocation | `request.edit_instruction` | typed marker |
| `generation_planning.py` invocation | literal `False` | generation |
| `prompt_enhancement.py` (generation candidate extraction) | literal `False` | generation |
| `reviewed_ledger.py` (replay bound to a saved digest) | literal `False` | the saved digest was built without the fold; a replay must reproduce it |
| `vlm_diagnostic.py` (ledger call, invocation) | literal `False` | diagnostic harness has no job kind |
| `scripts/r3_a0/planner_only.py`, `scripts/wp13_qwen_live.py` | literal `False` | planner-only measurements |
| `scripts/wp10_vlm_live_requalification.py` | `request.edit_instruction` | rebuilds the stored request |

**Proposed doc text for the PM (not edited):**

- `contracts/REQUIREMENT_PLANNER.md` (new section after "Where `requested_edit` goes (decision 554; V21)", and the header line "prompt `REQUIREMENT_LEDGER_V22`"): "**The command event (decision 561; V22).** `requested_edit` may also sit on an `event` item that is itself the order to edit (the command in the user's own words, never an action the image shows, never a relation or new item). At binding it becomes `BoundRequirement.edit_command` and never a ledger `requested_edit`, so ledger digests are unchanged. Only the edit-fragment fold reads it, and only when the request carries `edit_job: "edit-v1"` (typed field of `CorrectionRequest`, set by the Images Edit entry only). A repair may keep a fold of a flagged event, never raise one (`repair_raised_edit_flag`). The live effect of the V22 wording is `not_run`."
- `prompts/README.md`: replace the `REQUIREMENT_LEDGER_V21` row id with `REQUIREMENT_LEDGER_V22` and append "V22 (decision 561): the flag may also sit on the event that is the edit order itself".
- `contracts/DATA_MODEL.md`: `CorrectionRequest.edit_job` optional `"edit-v1"`.

**Checks, replay, mutants and audit:** see 0.15.

### 0.15 Attempt 2: checks, replay, mutants, Configuration audit (2026-11-05)

**Replay (CPU, `.tmp/ledger-fold/replay_full.py`, no model call), production flags ON:** the reply rows go through the real `RequirementPlannerService` with `RequirementPlanningInvocation(edit_instruction=request.edit_instruction)` where `request = CorrectionRequest(edit_job="edit-v1")`. SIMULATED (labelled, not stored model output): the V22 flags on the event rows (the saved V21 replies carry none), the re-spanned negative's answer and its edit proposal, edit9's audit answers.

- EDIT10: planner decision `complete`, ledger trusted, 7 -> 6 items, folded `requested_edit_negative_respan` (0,10 -> 4,10) + `edit_verb_event` (20,25); reconcile `edit`; `assemble_correction_pipeline_input`: `support_status ready`, `edit_request True`, `request_binding_problem None`.
- EDIT9: same path, folded both `edit_verb_event` (0,3) and (20,25); `edit_request True`, `request_binding_problem None`.
- Generation ledgers byte-identical: fold-off digests EDIT10 `1456a460...`, EDIT9 `6f602813...`, GENERATION `56a59fcc...` unchanged, also with the V22 flags set on the events (pinned test) and for GENERATION with `edit_instruction=True`. With the saved UNFLAGGED V21 rows and the marker ON, only Q2A folds (EDIT10: negative respan; EDIT9: nothing), the events stay: this is what production does until the planner emits the V22 flag.

**V21 -> V22 planner regression (`not_run` live):** suites run: `test_planner_*`, `test_merged_vlm_*`, `test_requirement_*`, `test_removal_*`, `test_clarification_contract`, `test_gemini_*planner*`, broad list below. Changes found and fixed: (a) the 6 prompt-revision pins V21 -> V22; (b) `test_planner_wf_fix` budget constants 3726/4 -> 3720/10 and the flag fragments; (c) the saved demo-2 edit8 reply (flag on the event `Đổi`) was REFUSED under V21 (`requested_edit_not_negative`) and now VALIDATES (it is exactly the shape decision 561 wants): `test_planner_flag_replay.py` rewritten, the flag on a new-object/relation item is still refused; (d) `test_planner_schema_codes` validator name; (e) `test_removal_requested_edit` pre-mortem 2.1: the event is no longer in the refused kinds. No other behavioural change in any planner replay/regression suite. A live Qwen/Haiku run of V22 is the PM's demo (`not_run` here).

**Checks (once, on the final bytes):** Ruff `check`: `All checks passed!`; `ruff format --check` on 39 changed/new `.py` files: `39 files already formatted`; mypy (project config, `src/image_correction`): `Success: no issues found in 456 source files`. Hypothesis `explore` profile on `test_ledger_fold.py`, `test_ledger_fold_classes.py`, `test_ledger_fold_marker.py`: 89 passed (property extended: event rows now draw the flag; removed events must be flagged). `ci` profile inside the broad run.

**Mutants (11, scratch copy, focused 5 test files, `-x`; all KILLED):** N1 fold ignores the event flag; N2 an event flag leaks into the ledger requirement; N3 the event flag is never read; N4 planner ignores the job kind; N5 planner repair hold drops the event check; N6 the hold treats a fold inside a flagged span as raised; N7 the request marker defaults to an edit job; N8 the Images Edit entry does not set the marker; N9 the merged hold drops the event check; N10 `correction_production` drops the marker; N11 a relation may carry the flag. Baseline (unmutated copy, configs/prompts copied in): 231 passed.

**Broad regression on the final bytes** (247 test files that import the changed modules, `-n 2`): `1 failed, 20637 passed, 7 skipped in 1942.32s`; the one failure is the date-dependent `test_claude_usd_budget.py::test_the_status_script_prints_amounts_only` (fixture month 2026-10, today 2026-11-05; unrelated, same as attempt 1). The 7 skips are host-capability skips (symlinks, open-file replace, pinned research converter).

**New/changed tests:** `tests/unit/test_ledger_fold_marker.py` (31 tests: event flag binding, refusal on other kinds, conflicting duplicate flags, flag x marker matrix on the ledger and through the planner service, marker serialization/round trip/refusal, only the Images Edit entry sets it, strict required job kind on the invocation and `MergedStep`, planner hold and merged hold); `test_ledger_fold_classes.py` (B10/B11 rewritten: unflagged depicted action kept on an edit job; flagged command dropped on an edit job only; caller AST test now checks each caller's argument); `test_ledger_fold.py`/`ledger_fold_shapes.py` (`flag_events`, `EDIT10_V22`/`EDIT9_V22` = SIMULATED flags); `test_edit_e2e_service.py` (marker assertion).

**Configuration audit (new field and flag):**

| Item | Class | Config / test |
|---|---|---|
| `CorrectionRequest.edit_job` `"edit-v1"` or None | protocol-bound (versioned wire literal; set by code at the Images Edit entry, not a deployment choice); None default is the generate-then-correct meaning and keeps old bytes | non-default (`"edit-v1"`) round trip, refusal of `"edit-v2"`, `""`, `True`, `1`, `"EDIT-V1"`; omitted while None; `test_only_the_images_edit_entry_sets_the_marker`; edit service asserts it |
| `RequirementPlanningInvocation.edit_instruction`, `MergedStep.edit_instruction`, `bind_merged_plan(edit_instruction=)` | typed required bool, no default | missing -> `ValidationError`; `"yes"`, `1`, None refused; non-bool `MergedStep` -> `TypeError`; generate + True refused; AST test of every caller |
| `requested_edit` on an `event` item (wire v7 boolean already advertised on the dependent branch) | protocol-bound; `_FLAGGABLE_KINDS` = {negative, event} | relation/entity/attribute/count/identity/global refused; event accepted; flag never reaches the ledger requirement |
| Fold gate (flag AND marker AND allowlist) | structural, no profile value (decision 559 Q4) | `test_no_profile_value_reaches_the_fold` still passes; marker x flag matrix |
| Prompt `REQUIREMENT_LEDGER_V22`, 3720-byte system text | artifact-bound; byte budget | `test_planner_wf_fix` over the 15 committed profiles (headroom 10) |
| Atomic credit limit | `configurable`: existing `max_atomic_excerpt_units`, reused | unchanged tests of that key |
| Defects | none open | n/a |

**PM follow-ups / not run:** live V22 behaviour of Qwen/Haiku (PM demo, paid call); post-edit verifier with a folded ledger on a real candidate; `prompts/README.md`, `contracts/REQUIREMENT_PLANNER.md`, `contracts/DATA_MODEL.md` still V21 (proposed text in 0.14); FLUX source-hash lists name `requirement_ledger.py`, `requirement_reconciliation.py`, `observation_audit.py` and `planner_wire_schema.py` (comment-only change this attempt), all changed: FLUX requal/evidence manifests affected; `test_claude_usd_budget` is date-dependent and the lifecycle auto-cancel test is a timing race (both unrelated, seen in attempt 1).

### 0.9 Plan and finish line

1. (After go) read V21 text and `change_kind` use for generation (U2); run the U1 offline replay.
2. Add fold + `folded_fragments` + `credited` wiring in `requirement_ledger.py`; trace the folded index in the attempt detail only if required.
3. Tests: edit10 and edit9 ledgers verbatim (7 -> 6, 8 -> 6, coverage `trusted`, folded ids recorded, reconcile of the edit10 replies no longer reports `observation_unresolved` for r4), the generated shapes above, Hypothesis property (invariant in 0.4), refusal/negative cases, a test that no profile key affects the fold.
4. Test sets from the brief once through `test_slot.py -n 2`; Ruff + mypy once; 3-10 mutants on the fold predicate (drop each clause in turn); fill the Configuration audit.
5. Finish line: edit10's saved planner reply yields a trusted 6-item ledger with r4 folded and covered; the stored audit replies reconciled against it leave exactly r0 (NOT_APPLICABLE) and r5 (dependency conflict) open, which Q1/Q2 decide; all brief test sets pass; Ruff, mypy, mutants reported. The attested-edit outcome of edit-vn-02 is `not_run` (needs the paid/GPU run) and cannot be claimed from this task.

## AUTO PROGRESS 2026-11-05T01:07:48+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-ledger-fold):
  - `## r3-ledger-fold`
  - `M prompts/vlm/requirement-planner.md`
  - `M scripts/r3_a0/planner_only.py`
  - `M scripts/wp10_vlm_live_requalification.py`
  - `M scripts/wp13_qwen_live.py`
  - `M src/image_correction/contracts.py`
  - `M src/image_correction/correction_production.py`
  - `M src/image_correction/edit_e2e_service.py`
  - `M src/image_correction/generation_planning.py`
  - `M src/image_correction/merged_vlm_edit.py`
  - `M src/image_correction/merged_vlm_generation.py`
  - `M src/image_correction/merged_vlm_repair.py`
  - `M src/image_correction/merged_vlm_service.py`
  - `M src/image_correction/planner_wire_schema.py`
  - `M src/image_correction/requirement_ledger.py`
  - `... 27 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ledger-fold/.tmp/ledger-fold/a2_taskfile3.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ledger-fold/.tmp/ledger-fold/a2_taskfile2.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ledger-fold/src/image_correction/planner_wire_schema.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ledger-fold/src/image_correction/requirement_ledger.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ledger-fold/.tmp/ledger-fold/a2_taskfile.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ledger-fold/.tmp/ledger-fold/mk_mut_a2.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ledger-fold/.tmp/ledger-fold/a2_append.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ledger-fold/.tmp/ledger-fold/a2_replay_patch.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ledger-fold/.tmp/ledger-fold/a2_marker_fix5.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-ledger-fold/.tmp/ledger-fold/probe2.py`
- last assistant text: Only the known date-dependent test failed. Record this in the task file, then clean scratch.
