> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Planner binding Attempt 3

## Task brief

- **Task name:** Planner binding Attempt 3, scorer fix and review follow-up (decisions 109-113).
- **Responsible role:** Implementer (AI Engineer / Developer).
- **Task difficulty and assigned model:** Medium with protocol risk; Claude Code, Sonnet 5.5 (`claude-sonnet-5-5`) via `.claude/agents/sonnet-implementer-high.md`; tier 2, attempt 3 (first Sonnet attempt after two Sol 6.1 attempts).
- **Reasoning effort and reason:** high; the scorer decides how a binding is judged against frozen gold, so a wrong rule biases the P5 comparison.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** fix the PM-triaged list from the two Attempt 2 reviews: v3 evidence-free inference validation (Sol P2), relation-span expressibility (SQ-1 P2), two missing guard tests (SQ-3) and two documentation gaps (SQ-4).
- **Current status:** REVIEWING; implementation and validation complete, independent delta review pending.
- **What was already done:** Attempt 2 candidate frozen in `.tmp/pb-a2/candidate-manifest.json`; reviews in `.tmp/review/PB_A2_REVIEW_SOL61.md` and `PB_A2_REVIEW_SONNET.md`.
- **Scope and affected files:** `scripts/wp13_planner_score.py`; tests `tests/unit/test_wp13_planner_score.py`, `tests/unit/test_planner_binding.py`, `tests/unit/test_requirement_planner.py`, `tests/unit/test_gemini_flash_lite_planner.py`; docs `contracts/REQUIREMENT_PLANNER.md`, `implementation-notes.md`, this file. `requirement_ledger.py` semantics are unchanged by PM decision. Frozen gold, `tasks/STATUS.md` and historical evidence are untouched.
- **Expected output:** scorer fix, tracked regressions, 3-6 targeted mutants, `.tmp/pb-a3/candidate-manifest.json` (previous manifest `.tmp/pb-a2/candidate-manifest.json`), about one-page handoff.
- **Acceptance criteria:** every v3 row gets inference/graph validation with or without item evidence; relation spans containing some but not all gold participants score `unscorable` (not `failed`) on v3 rows exactly as on legacy rows; the two survivors from SQ-3 are killed by tracked tests; contract and notes corrected; focused tests, flake8, ruff check/format and one mypy pass.
- **Constraints and security cautions:** canonical read-only `.venv`; worktree-source import assertion; project-local TMP; CPU only, one pytest process, no xdist, no installs, network, providers, GPU, secrets or real ledgers; no commit or push.
- **What must not be repeated:** broad mutant replays, full suite, old reviewer probes, evidence rebinding, frozen-gold edits.

### Configuration impact

None. The change is limited to an evaluation scorer rule, tests and documentation. It adds no model, provider, path, device, resource, concurrency, inference, timeout or lifecycle setting and touches no schema in `src/image_correction/config.py` and no profile. The scorer's span-inference rule mirrors the ledger's structural safety invariant and is protocol-bound.

## Detailed plan (executed)

1. Scorer `_validate_actual`: compute the span-contained entity set for every v3 item (dependent kinds only). Without `binding_evidence`, require `depends_on` to equal it; with evidence, keep the existing agreement/label checks. Share the rule through `_contained_entity_ids` and a single `DEPENDENT_KINDS` constant. Legacy (unversioned) rows are not validated by this rule.
2. Scorer `_binding_result`: the explicit (v3) expressibility rule applies only when the reply span contains no actual entity. Otherwise the structural rule applies, because the ledger accepts exactly the contained entities. Ledger semantics are unchanged (PM decision, pending user review).
3. Tests: scorer synthetic cases, producer-normalized cases (`runner._record`), a repair-feedback test and a Gemini diagnostic-vocabulary test.
4. Docs: contract scoring sentence and `planner_binding_ambiguous` row, `implementation-notes.md:9` mutant claim, A1 task handoff annotation. `tasks/STATUS.md` untouched.

## Completion report

- **Work completed:**
  - `scripts/wp13_planner_score.py`: v3 inference validation no longer depends on item evidence (Sol P2); relation spans that contain an entity score `unscorable` for outside gold participants on v3 rows, as on legacy rows (SQ-1 P2); `DEPENDENT_KINDS` replaces two duplicated literals.
  - Tests: 21 new cases in `test_wp13_planner_score.py` (12), `test_planner_binding.py` (4), `test_requirement_planner.py` (4) and `test_gemini_flash_lite_planner.py` (1).
  - Docs: `contracts/REQUIREMENT_PLANNER.md` (scoring sentence, `planner_binding_ambiguous` row), `implementation-notes.md:9` (lost 41/41 claim corrected), `tasks/R2_PLANNER_BINDING_TASK.md` handoff annotation.
- **Result and evidence:** CPU unit/mock_contract and synthetic replay only; no live, provider, GPU or quality claim. Environment: canonical `.venv` read-only, `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TMP/TEMP/TMPDIR under `.tmp/pb-a3/tmp`, `-p no:cacheprovider`, unique basetemp, one process, no xdist; `run_focused.py` and the mutant children assert the worktree import origin.

| Check | Command (abridged) | Result |
|---|---|---|
| Focused delta files | `$py .tmp/pb-a3/run_focused.py -p no:cacheprovider --basetemp=.tmp/pb-a3/pytest-04 tests/unit/test_wp13_planner_score.py test_planner_binding.py test_requirement_planner.py test_gemini_flash_lite_planner.py test_wp13_qwen_live.py test_prompt_segments.py test_requirement_ledger.py -q` | 382 passed, 0 failed, 6.5 s |
| Ruff | `ruff check --no-cache src tests scripts`; `ruff format --check --no-cache src tests scripts` | pass; 371 files formatted |
| Flake8 | `flake8` on the four changed test files | pass (the scorer script is outside the flake8 scope, as in Attempt 2) |
| Mypy, once | `mypy --platform win32 --cache-dir .tmp/pb-a3/mypy-cache src` | pass; 152 files (no `src` change in this attempt) |
| Targeted mutants | `$py .tmp/pb-a3/mutants.py` | baseline passed; 6 killed, 0 survived |

- **Targeted mutants (copied source, focused tests only, one worker):**

| Mutant | Changed guard | Result |
|---|---|---|
| evidence-free-no-inference-check | skip `set(depends) != inferred` | killed |
| validate-legacy-rows-too | drop the `!= "3"` continue | killed |
| relation-ignores-contained-entities | drop `and not _contained_entity_ids(...)` | killed |
| contained-includes-identical-span | drop the strictly-inside span exclusion | killed |
| feedback-drops-binding-branch (SQ-3a) | delete the `binding_` feedback branch | killed |
| gemini-path-drops-depends-on (SQ-3b) | drop `depends_on` from the field regex | killed |

- **Important changes and reasons:**
  - The relation rule is a restriction, not a new class: `unscorable` is the existing result for inexpressible participants (decision 86). The scorer now agrees with the ledger rule that an explicit set must equal the contained entities; otherwise a faithful reply (`[cup, table]`) is refused and a reply `[table]` was scored as a missing binding.
  - Evidence-free v3 items validate against inference instead of being rejected wholesale, so a legitimate inferred-only row stays valid. Non-dependent kinds expect an empty set.
  - Rejected alternative: changing the ledger to accept a superset of the contained entities. That is a product choice (decision 106 item 3); the PM keeps the refusal pending user review.
  - The frozen gold is unchanged. The ten gold relation items named in the Sonnet review (for example `vi-mug`, `zh-mug`, `en-repeated-cup`) have this shape, so the scorer now treats them like legacy rows; the shape is covered by synthetic and producer-normalized tests, and the frozen fixtures themselves were not re-scored in this attempt.
- **Problems, risks and remaining work:** none open in scope. Residual (P3, not in scope): SQ-2, in-word substring ambiguity (`hat` inside `that`), which P5 should measure. The first run of the new tests hit a stale `fixture-*` directory left by the earlier run (wrapper uses `exist_ok=False`); the directories were removed and the full set rerun. Review findings were not independently re-verified beyond the reproductions captured as tracked tests.

### Self-review (single-pass checklist)

| Dimension | Checked | Result |
|---|---|---|
| Correctness | Traced every producer path to evidence-free v3 items: omitted binding, `binding_unbound`, `binding_duplicate_conflict`, non-dependent kinds. All carry the structural inference or an empty set, so no valid row is refused. | pass |
| Edge and failure paths | Identical-span entity, standalone span, partial relation, wrong/extra/missing contained target, legacy rows, empty graphs. | pass (tests) |
| Evidence binding and security | Scorer input is untrusted evaluation data and fails closed with `ValueError`; no secret, ledger, provider or path access. | pass |
| Configuration | No setting added or changed; literals classified below. | pass |
| Lifecycle and cleanup | No process or resource added; all `.tmp/pb-a3` trees removed except cited evidence. | pass |
| Tests | Each new rule has a tracked test and a killed mutant; regression files rerun on final bytes. | pass |
| Docs | Contract scoring sentence and refusal table match the code; no other document describes the old scorer rule. | pass |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| v3 item without evidence must equal span inference | None (evaluation scorer rule, no setting) | `ValueError` on mismatch | None | `test_v3_item_without_evidence_must_equal_span_inference` (4 cases), `test_scorer_refuses_standalone_binding_stripped_of_evidence` | safety-bound |
| Relation expressibility restricted to contained entities when the span has an entity | None | scoring outcome `unscorable` | None | `test_relation_span_with_entity_leaves_outside_participant_unscorable` (3 cases), `test_relation_with_outside_participant_scores_unscorable_like_legacy` (2 cases), `test_relation_span_with_all_gold_targets_inside_still_passes` | protocol-bound (mirrors ledger rule) |
| `DEPENDENT_KINDS` set | None | frozenset replaces two duplicated literals | None | `test_explicit_scorer_evidence_refusals[kind]`, `test_dependent_with_the_span_of_an_entity_does_not_infer_that_entity` | protocol-bound |
| Repair feedback text for `binding_*` codes | None | text assertion | None | `test_repair_prompt_names_binding_refusals_without_coverage_wording` (4 codes) | protocol-bound (existing code, test added) |
| Gemini schema-field vocabulary includes `depends_on` | None | regex fullmatch | None | `test_binding_field_path_is_in_the_fixed_schema_vocabulary` | protocol-bound (existing code, test added) |
| Synthetic prompts, ids and mutation limits (60 s child timeout) | None | n/a | None | n/a | test-only |

- **not_run:** full or canonical suite, Linux/CI, live Qwen/Gemini, GPU, tokenizer or grammar qualification, quality and performance, P5 requalification, independent re-review (PM owns), A1/A2 mutant replays (superseded), commit and push.
- **Lessons learned:** none new beyond the existing hash-bound mutant discipline. The new-tests-meet-stale-fixture-dir collision came from the confining wrapper's `exist_ok=False`; delete `fixture-*` before rerunning.

## Handoff

- **Current status:** REVIEWING (candidate frozen in `.tmp/pb-a3/candidate-manifest.json`; independent delta review pending).
- **What was already done:** the PM-triaged list is implemented: evidence-free v3 inference validation, relation-span expressibility, SQ-3 tests, SQ-4 documentation. 382 focused tests pass; ruff, flake8 and one mypy pass; 6 of 6 targeted mutants killed.
- **What the next agent must do:** PM verifies the manifest hashes and obtains the delta review: only `scripts/wp13_planner_score.py` `_validate_actual`/`_binding_result` and the 21 new cases. Then PM merges `tasks/STATUS.md` (not touched), updates documentation once at acceptance, and plans P5 requalification (also measuring the SQ-2 in-word ambiguity rate). Ask the user whether the ledger should ever accept a superset of the contained entities.
- **What must not be repeated:** A1/A2 mutant sets, the 406-test run, legacy-replay differential, old reviewer probes, evidence rebinding, frozen-gold edits, full suite in the worktree.
