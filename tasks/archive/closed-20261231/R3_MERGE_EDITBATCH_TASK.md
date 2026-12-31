> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-MERGE-EDITBATCH: merge fixes, 8 pre-existing failures, decision 306

Implementer: `opus-merge-editbatch` (Claude Opus 5.5, effort high). Branch `r3-merge-editbatch-20261013`, base `2b0ab5e1`. R-252, R-073, R-050, R-248.

## Completion report

- **Work completed:** parts 1-2 of the brief, plus the PM's decision 306 addendum (A merge, B no cross-removal overlap refusal). Part 3 local-only failures were not touched (brief).
- **Result and evidence:** 1920 passed (`-n 2`, limiter) over 28 modules: `test_edit_batching*`, `test_count_*`, `test_audit_plan_count`, `test_candidate_coordinator`, `test_claude_config`, `test_r1_local_routes`, `test_auto_reference_off_golden`, `test_observation_audit`, `test_observation_verify`, `test_visual_verifier`, `test_visual_composition`, `test_support_assembly`, `test_correction_review_operator`. Golden pins unchanged (module passed; no repin). Import origin asserted: worktree `src/image_correction/__init__.py`.
- **Lint (final bytes, once):** `ruff check src tests scripts` "All checks passed!"; `ruff format --check src tests scripts` "846 files already formatted" (the first run flagged `visual_composition.py:769`, formatted, rechecked); `flake8 src tests` rc 0; mypy `--platform win32` and `--platform linux` "Success: no issues found in 278 source files".

### Part 1: merge regression (root cause)

- Refusal: `candidate_coordinator._count_attested`, `matched != required` (`matched = set()`). The fixture's q1 reading was `typed=False`: `observe_count(text, EXACT, 2, observed)` had no bound entity text, which COUNT-READING a3 (I3) requires (`count_observation.is_typed`). Production passes it (`count_removal.count_bindings` -> `observation_verify._counted`).
- Fix: the fixture (`count_reading()` binds `("apples",)`); no gate touched. On the merged head every FORGERY case had passed vacuously (untyped); each now refuses at its own gate (traced on a scratch copy).
- Added: T2 whole-chain attestation with the stored SAM M of the original source (`plain`, `re_edited`), five short-of-M G17 cases, relative COUNT unverifiable.

### Part 2: 8 pre-existing failures

- `test_claude_config.py` (6): the 301b price-row rule refused before each test's own capability check. New test-only `claude_fixtures.with_price_row` / `priced_settings` copy the profile's Haiku row ("not a published price"). The price-row rule is untouched and still covered by `test_claude_usd_budget.py` / `test_claude_escalation.py`.
- `test_r1_local_routes.py` (2): `_two_local_routes` keeps only `placement_mode_by_route` entries of the remaining routes and drops `editor_placed` when no mode names it. Each test's own refusal is still asserted.

### Decision 306b: no cross-removal kept-instance refusal

- `count_removal.check_removals_disjoint` deleted; its calls at the mint (`correction_review_operator`) and assembly (`support_assembly`) removed.
- Tests: Hypothesis `test_overlapping_removals_each_bind_their_own_selection`; `test_count_removal_pairs`: assembly READY with both unions, mint reaches registration with both selections; `test_edit_batching_counts` chain doubt `kept_instance_lost` (lost kept instance -> G17, fail closed).
- Kept: `bind_selection`'s within-set check (`count_removal_kept_instance_overlap`: a removal's own union touching its own unselected instance), not named by the PM. **PM decision pending user review.**

### Decision 306a: merging T2 removals of one target

- Assembly (`observation_audit`): removals whose `count_removal_names` meet form transitive clusters (ledger order). A cluster merges when every member is non-COUNT, non-negative, has one NFKC-casefolded SAM text, each k_i >= 1 and Σk <= 999. Result: one `count` region with `selection_count` Σk, one REMOVE edit listing every member id. Otherwise every member is named in REVIEW (`count_removal_same_entity`), as for T1 + T2.
- Plan validation (`audit_plan._validate_count_regions`): one non-negative requirement, or distinct non-COUNT non-negative members.
- Task (`count_removal`): each member text must read as -k_i of the SAM noun; Σk_i == `selection_count` (else `count_removal_count_mismatch`) and Σk < M (else `count_removal_not_surplus`). The lead (first member) is the selection's requirement id; keep excludes every member and its bound entities; the payload requirement is the member texts joined by newlines.
- Verification: `CountBinding.merged_change` = -Σk on every member. The request row carries `count_merged_change` (wire, `-999..-2`, needs `count_source`, non-COUNT). Each member reading types its own number; the candidate must show M - Σk (`count_observation.effective_change`). `count_check_status` / `attested_change` require the record's `merged_change` to equal the plan's. `candidate_coordinator._count_attested` already requires every member id to attest, and `stored_removal_source` checks the lead.
- Tests: `test_count_removal_merge.py` (15: merge, overflow by name, Σ mismatch, T1 + T2 refused, full-width spelling, Hypothesis merge-iff-all-T2 property for 2-3 removals, validator, member readings, `effective_change` property, record and request-row validators). `test_edit_batching_counts.py`: whole-chain merged attestation and six G17 doubts (kept instance lost, one member applied, unmerged member reading, selection not the lead, selection of one member's k, source not the stored M).

### Mutants (decision 110; scratch copy, focused tests, `-n 2`)

| Mutant | Focused tests | Result |
|---|---|---|
| `effective_change` admits merged == change | `test_count_removal_merge` | killed |
| `stored_removal_source` ignores the lead | `test_edit_batching_counts` | killed |
| `_bindings` drops Σk == k | `test_count_removal_merge` | killed |
| `_mergeable` admits a COUNT member | `test_count_removal_merge`, `test_count_removal` | killed |
| `observe_count` keeps a misfit merged change | `test_count_removal_merge` | killed |

Not mutated: the `merged_change` equality in `attested_change`. The record validator already recomputes the direction against the record's own merged change, so that mutant would be equivalent (defence in depth).

### Problems, risks and remaining work

- Risk: a merged member's verifier answer to "Remove one of the cups", after two were removed, may be `violated`. That fails closed and is never a false pass. Live behaviour is unmeasured.
- Finding: "Remove one more cup" and "Remove another cup" read as no change (`application_change` -> None), so they refuse `count_removal_count_untyped` with or without a merge. A member of any other non-COUNT kind whose text has no number (for example ENTITY "cups") also refuses untyped at the task.
- Part 3 (brief: local-only, not fixed): `test_edit_batching_config` over untracked `*.local.yaml` passed here (this worktree has none). `test_config::test_every_tracked_planner_profile_declares_the_language_neutral_settings`, `test_token_limit_config` and `test_auto_reference_config` (on `configs/*.local.yaml`): `not_run`, outside the brief's module set.
- `not_run`: full suite (worktree rule; Ubuntu CI is canonical); GPU, live VLM/SAM/editor (out of scope); reviewer `--hypothesis-profile=explore` (reviewer's job).

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| How T2 change texts read | `src/image_correction/count_observation.py`, `count_claims.read_change` at base `2b0ab5e1` | raw + probe | "Remove one of the cups" -> -1; "Remove another cup" / "one more" -> None | source-verified / experiment |
| How the chain attests each requirement id | `candidate_coordinator._count_attested` at `2b0ab5e1` | raw | iterates every requirement id of an edit; merged members each must attest | source-verified |
| External APIs | none: project-owned code only (pydantic `Field(ge, le, exclude_if)` already used in the module) | - | no new external API | source-verified |

### Configuration audit

Configuration impact: None. No new or changed operational value. A merge follows the existing plan semantics (decision 306 is a product rule, not a deployment choice), and Σk is bounded by the existing `COUNT_VALUE_MAX` protocol limit and the SAM M from `support_preview.max_plural_candidates`.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| `count_merged_change` bounds `-COUNT_VALUE_MAX..-2` | wire field, `VerificationRequirementInput` | pydantic `ge`/`le` + validator | n/a | `test_the_verifier_row_carries_the_merged_change_of_a_member_only` | protocol-bound (two members, each k >= 1) |
| Σk <= `COUNT_VALUE_MAX` in `_mergeable` | existing constant | assembly | n/a | property test | protocol-bound |
| Member texts joined by newline (selection payload), instructions joined by space | selection prompt payload / plan text | n/a | n/a | `test_two_t2_removals_of_one_target_are_one_counted_removal` | protocol-bound |
| Refusal names (`count_removal_*`) and validator messages | fixed codes | n/a | n/a | tests assert by name | protocol-bound |
| Fixture numbers (M, k, column masks) | tests only | n/a | n/a | n/a | test-only |

## Handoff

- **Current status:** done; **not committed**: the `git add`/`git commit` call was denied by the permission layer (footer: the PM commits). All changes are in the worktree on `r3-merge-editbatch-20261013`: 20 modified files plus untracked `tests/unit/test_count_removal_merge.py` and this task file.
- **What was already done:** parts 1-2, decision 306a/b with tests, docs (N087, `docs/note/README.md`, `contracts/AUDIT_PLAN.md`, `docs/verification.md`), checks above, 5 killed mutants.
- **What the next agent must do:** review (high-risk: evidence binding); the PM to decide whether to keep the within-set `count_removal_kept_instance_overlap` check and whether "remove one more/another X" should enter the change grammar; the Ubuntu CI on push.
- **What must not be repeated:** the lint/mypy runs and the 28-module pytest on these bytes; the 5 mutants; the T2-grammar probes above.
