> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PLANNER-CONTRACT implementation, attempt 1 (final report)

Agent `sonnet-planimpl` (AI Engineer, `sonnet-implementer-high`, Claude Sonnet 5.5, effort high). Branch `r3-planimpl-20261011`, base `ba8e1954`. No git write, no GPU/model/paid/network call, `.secrets/` untouched. Requirements: R3 planner contract (design: [R3_PLANNER_CONTRACT_DESIGN.md](R3_PLANNER_CONTRACT_DESIGN.md), recommendation R-A, decision 265). State: ready for single-pass review (attempt 1 self-reviewed).

## Result

Implemented in the brief's order: (1) superset binding in `resolve_planner_payload` mirrored in `validate_complete_graph`; (2) `assess_coverage(max_atomic_excerpt_units)`, no word list; (3) prompt `REQUIREMENT_LEDGER_V12` (two non-registered examples); (4) `_feedback_text`; (5) `RequirementPlannerService(primary_repair_attempts=0|1)`; (6) `claude.roles.planner_primary.repair_attempts` in `{0,1}`; (7) docs `contracts/REQUIREMENT_PLANNER.md`, `prompts/vlm/requirement-planner.md`, `prompts/README.md`. Ledger `LEDGER_CONTRACT_VERSION` "2" -> "3".

## Research evidence

| Source (version) | Raw/summary | Finding | Class |
|---|---|---|---|
| [R3_PLANNER_CONTRACT_DESIGN.md](R3_PLANNER_CONTRACT_DESIGN.md) at `ba8e1954` | raw | R-A rules, atomic limit, repair for Claude primary | design (PM-approved, decision 265) |
| [R3_PLANNER_CONTRACT_PREMORTEM_GEMINI.md](R3_PLANNER_CONTRACT_PREMORTEM_GEMINI.md) | raw | attack-class catalogue (NEG, UNI, BIND, VER, REP, CFG, EVI) | agent finding |
| `requirement_ledger.py`, `requirement_planner.py`, `claude_requirement_provider.py`, `claude_settings.py`, `requirement_runtime.py` at base | code inspection | `max_atomic_excerpt_units` already exists (config, [1,64], all profiles); `reviewed_negative_scope` already gives removal-only authority per denial-cue segment; ledger sha256 includes `contract_version`; stored v1 ledgers already forced to `needs_review` | code inspection |
| `ClaudeCallLedger.reserve` / `reserve_escalation` | code inspection | primary planner call is an evaluation-purpose reserve under lifetime role/global limits (decision 189); the per-job cap 3 (decision 236) applies only to escalation, which is refused with a Claude primary | code inspection |
| Consumers of `depends_on` (audit_plan closure, reconciliation, negative scope, support_assembly, prompt_enhancement, generation_keywords, auto_reference) | code inspection + test | over-binding only widens what must hold or is excluded; no false pass found | code inspection + tests |
| `test_configured_planner_token_budget_upper_bound` | test | rendered input bytes + 4096 output + image budget must stay < slot context 8192 | experiment (CPU) |

No external library function was newly used; no external-API evidence needed.

## Fail-closed allowlist invariant

A requirement is trusted only if (a) every word of the prompt is covered by an application-typed span or a planner excerpt of at most `max_atomic_excerpt_units` units, (b) every explicit `depends_on` is a superset of the entities contained in the item's span, and (c) the ledger was produced under contract version "3". Everything else (long excerpt, missing entity binding, `non_visual` listing, ledger decoded from version 1/2, refused or failed repair) yields `needs_review` or a failure; nothing is promoted by a word list.

## Pre-mortem dispositions

Tests are in `tests/unit/test_planner_contract_v3.py` (41 test functions, 46 cases incl. 5 Hypothesis properties) unless noted.

| Rows | Disposition | Evidence |
|---|---|---|
| NEG-01, NEG-03, NEG-05, quantity (NEG-04) | accepted | tests `test_neg_*`, `test_negation_rows_never_reach_trusted`, quantity test; protection = atomic coverage + existing `reviewed_negative_scope` (no lexicon) |
| NEG-02 | rejected | the blocking-gap threshold is profile-configured and unchanged; `test_neg_02_the_blocking_gap_threshold_is_profile_configured` shows it is the configured value, not a new constant |
| UNI-01, 02, 04, 05 | accepted | `test_uni_*`, `test_unicode_*`, `test_quoted_*` + property tests |
| UNI-03 (fullwidth Latin under-count) | rejected | every alnum run counts >= 1 unit so it cannot under-count; property test over mixed scripts |
| Invariant 2 (neutral-word lexicon) | rejected | CLAUDE.md section 10 forbids keyword matching (PM decision 1) |
| BIND-01..04 | accepted | `test_superset_*`, `test_over_*`, `test_unknown_*`, `test_global_*`, binding property, plus adapted `test_planner_binding.py`; over-binding reconciliation test |
| VER-01..03 | accepted | `test_ver_*`, `test_revision_*` (v1 and v2 ledgers decode to `needs_review`, `upgraded_from_version`, sha binds version) |
| REP-01..04 | accepted | `test_rep_*` (disabled = 1 call; one repair settles; refused repair recorded and first ledger stands; provider refuses an unpermitted repair; no repair without replayable content) |
| CFG-01..03 | accepted | `test_cfg_*` (validation {0,1}, override via profile, four profiles carry `repair_attempts: 0`) |
| Fan-out cap | rejected | PM decision 4; over-binding tests show verification only gets stricter |
| EVI-01..04 | stale evidence only | listed below; nothing regenerated |

## Configuration impact and audit

| Item | Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `repair_attempts` | `claude.roles.planner_primary.repair_attempts` | `ClaudePlannerPrimarySwitch` int in {0,1}; service refuses it for a non-Claude primary | `configs/claude-vlm.example.yaml`, `dev.yaml`, `linux-h200.yaml`, `evaluation/r3-gen-8gb.example.yaml` (all `0`) | `test_cfg_primary_repair_attempts_are_validated`, `test_rep_*` (value 1 runs a repair, value 2/-1 rejected) | configurable |
| atomic limit | `requirement_planner.max_atomic_excerpt_units` (existing, [1,64], default 4) | existing | all profiles | `test_cfg_*` non-default value changes the verdict | configurable |
| gap threshold / dead fraction | `requirement_planner.min_blocking_uncovered_run_units`, `max_uncovered_unit_fraction` (existing, unchanged) | existing | all profiles | NEG-02 test | configurable |
| ledger contract version "3" | n/a | before-validator for "1"/"2" | n/a | VER tests | protocol-bound |
| `PLANNER_PROMPT_REVISION = "REQUIREMENT_LEDGER_V13"` (attempt 2; was V12) | n/a | pinned in `test_requirement_planner.py` | prompt doc | revision/text tests | artifact-bound |
| cap 3 Claude calls per job | unchanged (decision 236) | n/a | n/a | not raised | safety-bound |
| `FIXTURE_ATOMIC_LIMIT = 64`, `max_excerpt_units=8/16` in fixtures | test helpers | n/a | n/a | n/a | test-only |

Unclassified literals: none. Defects: none known.

## Changed files

Source: `requirement_ledger.py`, `requirement_planner.py`, `claude_settings.py`, `claude_requirement_provider.py`, `requirement_runtime.py`, `reviewed_ledger.py`, `reviewed_authorizations.py`, `correction_review_operator.py` (the last three use `LEDGER_CONTRACT_VERSION` instead of a hard-coded "2"). Configs: 4 profiles. Docs: 3. Tests: new `test_planner_contract_v3.py`; adapted `test_planner_binding`, `test_requirement_ledger`, `test_requirement_planner`, `test_claude_config`, `test_generation_number_sense`, `test_generation_retrieval_attacks`, `test_missing_object_placement`, `test_wp8_live`, `registry_authority_fixtures`, `test_auto_reference_off_golden` (pins), fixture `reviewed-authorization-v2-a3-pin.json` (only `review_bundle_sha256`).

## Stale evidence (not regenerated, not faked)

- Reports bound to the old ledger/prompt: `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`.
- Golden pins recomputed with each test's own procedure because the profile bytes and ledger version changed: dev profile digest `65f818e0...3b93a`, h200 `68acd9df...ba2e`, edit bundle `22ec156e...2cbb`, edit outcome `9ae0aca7...124f`, no-op outcome `c620daec...5fe0`; the other seven profile pins are unchanged.

## Tests, lint, mutants

- `test_slot.py` wrapper, `-n 2`: the four planner files (`test_planner_binding_live_fix`, `test_planner_binding`, `test_planner_contract_v3`, `test_requirement_planner`) green; `test_auto_reference_off_golden`, `test_claude_config`, `test_reviewed_authorizations` green. Earlier this attempt: 117 files touching ledger/planner/Claude settings (chunked) and a 5035-test prompt-related run; every failure found was fixed (generation fixtures 33, placement 21, token budget 2, authorizations 1, wp8_live 2, planner_binding_live_fix 1). The planner files were re-run after the last prompt compaction; the 117-file run was not repeated after it (prompt text only; `test_planner_binding_live_fix`, the token budget and `test_requirement_planner` re-run green).
- Hypothesis: 5 properties, `ci` profile; also run under `--hypothesis-profile=explore` earlier, green.
- Lint once on 19 changed files: `ruff check` "All checks passed!"; `ruff format --check` exact output: `19 files already formatted`; flake8 no output; mypy: no error in `src`; the remaining errors are in untouched lines of other test files (pre-existing untyped test code, e.g. `test_wp8_live.py`, `registry_authority_fixtures.py`) and none in `test_planner_contract_v3.py` in the combined run. Two tests were added after the lint run (`test_rep_provider_refuses_...`, `test_rep_nothing_to_replay_...`); that file was then re-checked with ruff check, ruff format --check (`1 file already formatted`) and flake8 (clean).
- Mutants (scratch copy, focused tests, 2 workers), 9 total: M1 `<=`->`<` in atomic cover: killed. M2 superset -> `!=` in `validate_complete_graph`: killed. M3 count every span as atomic: killed. M4 v2 upgrade disabled: killed. M5 superset check removed in `resolve_planner_payload`: killed. M6 provider permits REPAIR with `repair_attempts=0`: survived first, killed after adding `test_rep_provider_refuses_a_repair_the_profile_does_not_permit`. M7 `_primary_repair_attempts >= 0`: killed. M9 repair without replay content: survived first, killed after adding `test_rep_nothing_to_replay_is_never_repaired`. M8 drop the CLAUDE provider-kind check in `_primary_repair_due`: survived; equivalent because the constructor already refuses `primary_repair_attempts >= 1` for a non-Claude primary (defence in depth, left in place). A first batch of five mutants returned rc=3 (pytest INTERNALERROR, missing scratch `.tmp/pytest`); those were discarded and rerun, not counted.
- `not_run`: live re-measure (<= 10 Haiku calls on the 5 e2e prompts plus local 2B on 60 prompts; later PM step); the four qualification reports; GitHub CI / full suite (worktree rule); Windows+Linux dispatch; GPU tests.

## PM decisions (all "PM decision pending user review")

1. Ledger bump to "3": a stored "2" ledger is upgraded like "1" (`upgraded_from_version="2"`, forced `needs_review`); the ledger holds no raw prompt, so re-evaluation is impossible.
2. `words_uncovered` is no longer excused by `non_visual`, so it agrees with the verdict and the repair feedback names the words that keep a ledger untrusted.
3. The Claude repair also fires for a complete-but-untrusted ledger (otherwise it would never fire once binding conflicts vanish).
4. OPEN QUESTION on brief decision 3: its premise does not match the code. The primary planner call is an evaluation-purpose call under the lifetime role/global budget (decision 189); the per-job cap of 3 exists only for escalation, which a Claude primary refuses. The repair therefore counts against the lifetime budget; on exhaustion the attempt is recorded as `PROVIDER_FAILURE` and the first ledger stands as `needs_review`. No cap raised, no new cross-purpose per-job counter added. Please confirm or request a per-job counter.
5. No fan-out cap (decision 4): no over-binding false pass found. Residual quality effect, not a pass path: an over-bound attribute can enter an extra entity's retrieval query in `auto_reference_keywords._query`.
6. UNI-03 and the lexicon rejected (see table).
7. Fixture and pin refresh, including larger labelled atomic limits (64, 8, 16) in test fixtures that bind whole-sentence excerpts.
8. Prompt V12 compacted to fit the 8192-token slot: the CJK example line was dropped, `event = action`, "clothing" dropped from the attribute list, examples kept to two segments.

## Handoff labels

**Current status:** implementation, tests, lint and mutants done; ready for review. Nothing committed or pushed.
**What was already done:** everything under Result; docs and pins refreshed; scratch under `.tmp/planimpl/` removed.
**What the next agent must do:** review the delta (single pass); answer PM decision 4 (budget premise); run the live re-measure and regenerate the four stale reports (PM step); CI dispatch with the user's go-ahead.
**What must not be repeated:** the 117-file regression and 5035-test run (fixed and green); the lexicon and fan-out cap (rejected by decision); re-deriving the pins (recompute only if the profile bytes or ledger version change again).

## Attempt 2 (agent `sonnet-planimpl2`, Sonnet 5.5, effort high): fixes for the deduplicated review findings

Requirements R-206, R-244, planner and ledger rows. Decision 265 as approved; repair budget option A. Every finding is fixed as a bug class (siblings probed in tracked tests), not as the reported instance.

### Per-finding table

| # | Class | Fix | Siblings probed | Tests |
|---|---|---|---|---|
| F1 | Prompt illustrations not machine-checked | `PLANNER_ILLUSTRATIONS` is data; `_render_illustrations` derives every index from item order (`a stone shelf` is entity 5, relation `[0,5]`); doubled quotes removed; revision `REQUIREMENT_LEDGER_V13` | both illustrations, indexes in the rendered prompt, not registered probes | `test_planner_binding_invariants.py::test_every_prompt_illustration_is_a_trusted_ledger` (turns BOTH into payloads, asserts a trusted ledger), `test_prompt_illustrations_state_their_own_indexes`, `test_illustration_sentences_are_not_registered_probe_prompts`; `test_planner_contract_v3.py::test_worked_examples_are_trusted` |
| F2 | Fan-out binding with no entity in the excerpt | `_fans_out` / blocking `binding_fan_out` for attribute, count, identity: bind exactly the contained entities, or exactly one target when none is contained; same rule in `validate_complete_graph` (durable decode); relation/event/negative keep the participant-list superset; contract text corrected (over-binding allowed only to entities the excerpt names) | `green` bound to `[0,1,2]`, count, identity, relation/event/negative lists, exact-contained and single-target controls, stored v3 ledger with fan-out | `test_attribute_count_identity_fan_out_is_refused` (6 cases), `test_single_subject_and_exactly_contained_bindings_stay_valid`, `test_participant_kinds_may_still_list_several_entities`, `test_negative_binding_to_several_entities_is_a_participant_list`, `test_stored_v3_ledger_with_fan_out_is_rejected_on_load`, two Hypothesis binding properties |
| F3 | Repair not monotonic | `_reply_obligations` re-resolves the first reply; a repaired ledger is trusted only if every provider-authored non-entity item (kind plus located span, excerpt within the atomic limit) survives, else `needs_review` with `planner_repair_dropped_requirement`; comment at the repair site corrected | Gemini coarsening ("A vintage red" / "sports coupe"), Opus dropped `three`/`red`, negative absorbed into an entity, first reply refused for fan-out then repaired | `test_repair_that_coarsens_attributes_into_entities_is_not_trusted`, `test_repair_that_absorbs_a_negative_into_an_entity_is_not_trusted`, `test_repair_that_fixes_a_binding_refusal_keeps_the_obligations`, `test_repair_obligations_come_only_from_a_reply_that_resolved`, `test_property_a_repair_is_trusted_only_when_it_keeps_every_obligation`, `test_rep_repair_that_drops_a_requirement_is_not_trusted`, `test_rep_repair_that_keeps_every_requirement_is_trusted` |
| F4 | Sham fixtures | the four tests rewritten: every word inside an atomic excerpt of at most 4 units, the fixture embodies the defect, the real outcome is asserted | quantity, NFD, `WEISSES`, `on` inside `afternoon`, repeated `cup`, quoted sign, pronoun | `test_quantity_row_uncovered_qualifier_never_reaches_trusted`, `test_unicode_rows_fail_closed[UNI-01,UNI-04,UNI-05]` (each with a trusted control), `test_repeated_entity_excerpt_is_ambiguous_and_never_trusted`, `test_rep_repair_that_drops_a_requirement_is_not_trusted`; residuals asserted by name: `test_quantity_row_absorbed_into_an_entity_is_the_recorded_neg_04_residual`, `test_quoted_text_typed_as_an_entity_is_a_recorded_residual`, `test_pronoun_referent_mis_binding_is_the_recorded_bind_02_residual` |
| F5 | Entity extracted from identity text | blocking `binding_entity_in_identity`: an ENTITY strictly inside an IDENTITY span of the same segment refuses the ledger's requirements | `"NO SMOKING"`, `"NO PETS ALLOWED"`, other nested positions, identity equal to its entity (allowed) | `test_entity_inside_identity_text_is_refused[...]`, `test_entity_inside_identity_text_is_refused_for_any_nested_position`, `test_identity_equal_to_its_entity_is_not_nested` |

### P3 items

| Item | Status |
|---|---|
| `max_atomic_excerpt_units <= 64` in `resolve_planner_payload`, `assess_coverage` (and `planner_segments`) | fixed: `_require_atomic_limit`; `test_atomic_limit_is_bounded_by_the_configuration_ceiling`; six `test_missing_object_placement.py` calls that passed 100 now pass 64 |
| SUCCEEDED + untrusted + repair fires | fixed: `test_rep_succeeded_but_untrusted_first_reply_is_repaired` (mutant M5) |
| REPAIR rendering vs the 8192-token slot | structure test added (`test_repair_rendering_extends_the_system_text_and_adds_a_bounded_delta`); a byte bound is NOT provable (previous reply and problems are added); NORMAL headroom is now 23/42/32 bytes (was 26/45/35): residual 5 |
| `primary_repair_attempts` required keyword | fixed at every call site, including 8 subclass call sites (`test_correction_gate`, `test_correction_gate_prior`, `test_generation_correction_adapter`, `test_generation_planner`, `test_wp8_grounding`); `test_primary_repair_attempts_is_a_required_keyword` |
| Test-only limits 4/8/16/24/64 | labelled `test-only` in `test_missing_object_placement.py` |
| Stale-report list | below |

Other test edits forced by the new rules: `test_generation_retrieval_attacks.py` (the Hypothesis generator draws at most one target for an attribute) and `test_requirement_planner.py` (feedback wording).

### Configuration audit (rows changed in attempt 2)

| Item | Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `primary_repair_attempts` | `claude.roles.planner_primary.repair_attempts` (0 or 1) | required keyword of the service | 4 profiles, all `0` | `test_primary_repair_attempts_is_a_required_keyword`, `test_rep_*` (value 1 repairs) | configurable |
| atomic limit | `requirement_planner.max_atomic_excerpt_units` | int, 1..64, not bool, enforced in three functions | all profiles | ceiling test; `test_cfg_*` | configurable (64 is a protocol-bound ceiling) |
| `PLANNER_PROMPT_REVISION = "REQUIREMENT_LEDGER_V13"` | n/a | pinned in `test_requirement_planner.py`, `test_planner_contract_v3.py` | prompt docs | revision/text tests | artifact-bound |
| `binding_fan_out`, `binding_entity_in_identity`, `planner_repair_dropped_requirement` | n/a | blocking-issue allowlist, no word list | contract doc | tests above | protocol-bound |
| test limits 4/8/16/24/64 | test helper | n/a | n/a | n/a | test-only |

Unclassified literals: none. Defects: none known.

### Stale evidence (not regenerated, not faked)

The V13 revision, the ledger-3 fan-out and identity rules and the changed bytes of `requirement_planner.py` and `requirement_ledger.py` stale every record bound to them:

- Measurements under prompt V11/V12: the V11 planner measurements (R2 binding completion report, WP13 planner scores), and the figures in `tasks/R3_HAIKU_PLANNER_DIAG_TASK.md` and `tasks/R3_PLANNER_CONTRACT_DESIGN.md`.
- Recorded evidence that hashes these sources: `scripts/wp9_gemini_diagnostic.py:68-69`, `scripts/wp10_vlm_live_requalification.py:55-58`, `scripts/wp13_qwen_live.py:422`.
- The managed SDXL capacity-one qualification report (`tasks/R1_ROUTE_INTEGRATION_QA_TASK.md:41`).
- `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`.
- Attempt-1 golden pins are unchanged by attempt 2 (the golden tests pass).

Regeneration belongs to the owning, separately authorized runs.

### Checks (project `.venv`, `test_slot.py`, `-n 2`, `PYTHONPATH` and `-o pythonpath` = worktree `src`, `image_correction` origin asserted)

- First sweep, 58 files that build planner payloads or services: 5294 passed, 2573 failed. Causes, all fixed: 2528 from test-only limit 100 above the new ceiling 64; subclass constructor calls without the required keyword; one Hypothesis generator drawing two targets for an attribute; one feedback wording pin.
- After the fixes: the affected files 484 passed; `test_missing_object_placement.py` 3594 passed; `test_auto_reference_off_golden`, `test_auto_reference_reader_inventory`, `test_claude_config`, `test_json_inventory_indirection`, `test_requirement_runtime`, `test_reviewed_authorization_bindings`, `test_reviewed_authorizations`, `test_planner_wire_schema`, `test_planner_contract_v3`, `test_planner_binding_invariants`, `test_evidence_hash_scopes`: 762 passed, 1 skipped; every other test file that mentions "inventory" (43 files, includes the R3 depth tests): 6282 passed, 4 skipped.
- `ruff check`: `All checks passed!`. `ruff format --check`: `19 files already formatted`. flake8: no output. mypy (project scope `src/image_correction`): `Success: no issues found in 257 source files`. Two source files had CRLF endings (HEAD is LF) and were normalised.

### Mutants (scratch copy, each confirmed to load; baseline on the copy 166 passed)

| ID | Mutation | Result |
|---|---|---|
| M1 | `_fans_out` always False | killed |
| M2 | no-entity branch of `_fans_out` removed | killed |
| M3 | entity-in-identity condition inverted | killed |
| M4 | repair-obligation check disabled | killed |
| M5 | SUCCEEDED plus untrusted clause of `_primary_repair_due` disabled | killed |
| M6 | ceiling 64 raised to 10000 | killed |
| M7 | IDENTITY removed from the single-subject kinds | killed |
| M8 | fan-out check removed from `validate_complete_graph` | killed |
| M9 | `_review_ledger` ignores the forced verdict | killed |

Each ran the four focused files (`test_planner_contract_v3`, `test_planner_binding_invariants`, `test_requirement_planner`, `test_requirement_ledger`) with `-x`.

### Residuals (recorded; none relaxes a gate)

1. A first reply that never resolved (schema failure) imposes no repair obligation (Gemini's attempt-1-schema-failure form).
2. Relation, event and negative may list extra same-segment participants (n-ary); a violated one routes to review.
3. An explicit empty `depends_on` on an attribute or count is accepted.
4. NEG-04 / ADV10 absorption inside one atomic excerpt, entity-typed quoted text and BIND-02 pronoun mis-binding stay trusted without a word list; the downstream observation stage is the guard.
5. NORMAL headroom is 23/42/32 bytes; the REPAIR rendering byte bound is not provable; the real tokenizer count is `not_run`.
6. `scripts/wp13_planner_score.py` keeps its historical scorer rule.

### `not_run`

- The roughly 77 other test files that mention planner or ledger words but neither build planner payloads nor construct the service (the canonical full suite is the Ubuntu CI of the push; worktrees never run it).
- Live Qwen, Claude and Gemini planner runs and the tokenizer count (no provider, model or network by brief).
- Windows and Linux CI (needs the user's go-ahead, decision 258).
- Replay of attempt-1 mutants (their targets are superseded by the nine above).

### Handoff labels

- **Current status:** all five findings and the P3 list are implemented and tested in worktree `r3-planimpl`; lint, format, flake8 and mypy are clean; scratch deleted; nothing running. Nothing committed (no Git write by brief).
- **What was already done:** F1-F5 as classes with tracked tests (`test_planner_contract_v3.py`, new `test_planner_binding_invariants.py`), prompt V13, ceiling 64, required `primary_repair_attempts`, docs (`contracts/REQUIREMENT_PLANNER.md`, `prompts/README.md`, `prompts/vlm/requirement-planner.md`), nine mutants killed.
- **What the next agent must do:** review the delta only (the five findings, the 64 ceiling, the required keyword and the subclass call sites); the PM integrates, updates STATUS, PROJECT_CONTEXT and implementation notes once, and decides on the residuals and the stale-report regeneration.
- **What must not be repeated:** the broad planner-keyword sweep (done, see Checks), the attempt-1 finding analysis, a word list or a new few-shot for NEG-04, a rewrite of the four sham tests.

## Attempt 3 (agent `sonnet-planimpl3`, Sonnet 5.5, effort high): residual P2/P3 fixes after round 2

Requirements R-206, R-244. Decisions 130 (class fixes), 265 (no word list), 276 (repair is strict, names no provider). Worktree `r3-planimpl` at `9ade41a5`; no git writes.

**Configuration impact: None.** No setting, default or model choice is added. The 64 ceiling and the limits of attempts 1-2 are unchanged.

### Findings

| Finding | Root cause / class | Fix | Tests |
|---|---|---|---|
| N1 P2: Qwen REPAIR had no obligation check | The check lived at the Claude call site, so each provider needed its own copy. Class: a repair path that skips decision 276 | `_hold_repair_to_first_reply` (`requirement_planner.py:1112`) runs inside `_attempt` for every `PlannerAttemptKind.REPAIR`; the call-site copy is deleted. A third provider cannot skip it | `test_every_provider_repair_that_loses_a_requirement_is_not_trusted` and `..._keeps_the_obligations_is_trusted` (claude and qwen, three forms each); property `test_property_no_provider_repair_is_trusted_while_it_loses_an_obligation` |
| N2 P2: every over-limit non-entity item was exempt | The exemption was wider than its purpose (the `global` catch-all). Class: an exemption broader than its reason | `ReplyObligation.atomic`. Atomic items keep an exact (kind, span) match. An over-limit non-global item needs at least one same-kind repaired item whose span lies inside it (containment, not overlap). Only the over-limit `global` is exempt | Opus's `LONGNEG` probe (`test_repair_that_drops_a_long_negative_is_not_trusted`); the split stays trusted; `test_long_non_global_item_must_survive_a_repair_as_the_same_kind[attribute,count,event,identity,negative,relation]`; retype, crossing-span and short-span narrowing tests; global exemption test |
| N3 P3: quoted text split across items or crossing the quotes | The identity-nesting rule sees only identity items. Same class as the recorded entity-typed quoted text residual | Not fixed, by decision 265. A quote-aware check needs a per-script quote taxonomy, which the span rule avoids. Residual named in the contract doc (identity bullet) | `test_quoted_text_split_across_items_is_a_recorded_residual` |
| N4 P3: UNI-01 fixture not NFD | A literal backslash string | Real `unicodedata.normalize("NFD", "cà phê")`. Production behaviour was already correct | UNI-01 plus `test_uni_01_fixture_excerpt_is_real_nfd_text` |
| N5 P3: one word bound to two entities through overlapping single-target excerpts | Equal to single-target mis-binding (BIND-02) | Not fixed; recorded residual | `test_one_word_bound_to_two_entities_by_overlapping_excerpts_is_a_recorded_residual` |

Sibling forms probed for N2: negative, relation, event, identity, attribute and count (all six now need a same-kind item inside the span); retype to another kind; a repaired item that crosses the span edge; a repair that splits the long item (trusted); a repair that narrows a short item (needs_review, exact span).

### Checks (each run once on the final bytes)

- Focused run, `test_slot.py`, `-n 2`, basetemp in the worktree: `test_planner_contract_v3`, `test_planner_binding_invariants`, `test_requirement_planner`, `test_requirement_ledger`, `test_planner_binding`, `test_planner_binding_live_fix`, `test_claude_config`, `test_evidence_hash_scopes`. **470 passed** in 80.49 s. After that I added one test (short-span narrowing, from mutant M8) and re-ran `test_planner_binding_invariants` alone: 52 passed.
- `ruff check`: `All checks passed!`. `ruff format --check`: `3 files already formatted` (the three changed Python files). flake8 on them: no output, rc 0. `mypy src/image_correction`: `Success: no issues found in 257 source files`.
- Line endings: LF, no CR in the diff.
- Fail on `9ade41a5`: the old planner source (scratch copy, plus a one-line stub for the new helper name so the test file imports) fails 16 new tests: the obligations-from-resolved-reply test, the over-limit global test, the three qwen provider forms, both properties, the long-negative probe, the crossing-span and retype tests, and the attribute/count/event/identity/negative/relation kind forms. Without the stub the file fails at collection.
- Mutants (scratch copy, each confirmed applied, `-x`, three planner test files):

| Mutant | Change | Result |
|---|---|---|
| M1 | hold in `_attempt` skipped when `primary_repair_attempts == 0` (Qwen) | killed (`..._not_trusted[coarsened-attributes-qwen]`) |
| M2 | non-atomic obligations count as met | killed (long-negative test) |
| M3 | `global` exemption removed | killed (global exemption test) |
| M4 | kind check dropped from containment | killed (long-negative test) |
| M5 | containment loosened to overlap | killed (crossing-span test) |
| M6 | `_hold_repair_to_first_reply` always returns `repaired` | killed |
| M7 | non-atomic items not collected as obligations | killed (global exemption test) |
| M8 | atomic exact match loosened to containment | **survived** first; I added `test_repair_that_narrows_a_short_item_span_is_not_trusted`, then it was killed |

### `not_run`

Live provider calls, the tokenizer count, `--hypothesis-profile=explore`, the full suite and CI (worktree rule, decision 258), Windows/Ubuntu CI.

### Stale evidence scopes

The planner source bytes changed again, so records that hash `requirement_planner.py` stay stale, as in attempt 2: `scripts/wp9_gemini_diagnostic.py:68-69`, `scripts/wp10_vlm_live_requalification.py:55-58`, `scripts/wp13_qwen_live.py:422`, the capacity-one report (`tasks/R1_ROUTE_INTEGRATION_QA_TASK.md:41`) and the V11/V12 measurements. The prompt revision stays V13 (no prompt text changed). Nothing else is newly stale.

### Configuration audit

| Row | Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Repair obligation check | none (decision 276 invariant) | n/a | n/a | the provider-parametrized tests above | `safety-bound` |
| Atomic flag uses the atomic limit | existing `max_atomic_excerpt_units` (ceiling 64) | existing `_require_atomic_limit` | existing | existing override tests | `configurable` |
| `RequirementKind.GLOBAL` exemption | none | n/a | n/a | global exemption test | `protocol-bound` (the catch-all kind) |
| Diagnostic code `planner_repair_dropped_requirement` | none | n/a | n/a | the repair tests | `protocol-bound` |
| Test constants (`LONG_*`, `COUPE`, ...) | none | n/a | n/a | n/a | `test-only` |

No `defect` literal remains.

### Residuals

N3 and N5 (above), plus the attempt-2 residuals unchanged. The downstream observation stage is their guard (decision 265).

### Handoff

- **Current status:** N1, N2 and N4 fixed with tracked tests; N3 and N5 recorded as named residuals (tests plus contract wording). Ready for the PM's delta review.
- **What was already done:** the shared repair hold, the atomic/non-atomic obligation split, the contract doc, 8 mutants (one added test), lint and the focused run.
- **What the next agent must do:** review the delta only (`_unmet_obligations`, `_hold_repair_to_first_reply`, the `_attempt` hook, `_reply_obligations`, the new tests); the PM updates STATUS, PROJECT_CONTEXT, implementation notes and the stale-report list once at acceptance.
- **What must not be repeated:** the fan-out, identity-quote, version and few-shot checks of attempt 2; the focused run on unchanged bytes; a word list or quote taxonomy for N3.
