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
| `PLANNER_PROMPT_REVISION = "REQUIREMENT_LEDGER_V12"` | n/a | pinned in `test_requirement_planner.py` | prompt doc | revision/text tests | artifact-bound |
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
