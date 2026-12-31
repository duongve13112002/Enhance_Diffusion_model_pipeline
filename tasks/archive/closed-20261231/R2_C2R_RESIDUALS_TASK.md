> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 C2R: close the C2 wrong-authorization residuals (code only, no GPU)

## Task brief

- **Task name:** R2 C2R, C2 placement residual fixes.
- **Responsible role:** Developer (AI Engineer).
- **Task difficulty and assigned model:**
  - Medium to moderately hard, high-risk (edit authorization).
  - Codex, GPT-6.1 Sol (`gpt-6.1-sol`), tier 2, attempt 1.
  - Reviews: a fresh Sol 6.1 and a fresh Opus 5.5 (`opus-qa-high`).
- **Reasoning effort and reason:** high. The fixes are local, but each one touches the count and negative binding that decides `edit_authorized`.
- **Preloaded skills:** `config-audit` and `handoff-report` (Codex: follow the same checklists in AGENTS.md sections 5 and 13).
- **User decision 129 (2026-10-03):** "fix it if it can be fixed, not too strictly". Best effort on a bounded scope. A residual that cannot be closed cheaply and safely stays a recorded residual. It must not grow the grammar or turn into a redesign.
- **Objective:** close the residuals in which C2 adds the wrong number of objects and still authorizes the edit. The residuals that only over-refuse are out of scope: they send the case to review, which is safe.
- **Current status:**
  - C2 was accepted at Attempt 9 and merged on main (`c817263`).
  - The reviews list the residuals:
    - `.tmp/worktrees/c2-20261002/.tmp/review/C2A9_REVIEW_OPUS55.md` (R1, N2, N3, N4);
    - `C2A7_REVIEW_OPUS55.md` (R-B);
    - `C2A8_REVIEW_OPUS55.md` (N2, Roman letters).
  - The C2 record is `tasks/R2_C2_MISSING_OBJECT_PLACEMENT_TASK.md`, and the design summary is at `docs/architecture.md:42`.
- **Scope and affected files:** `src/image_correction/observation_audit.py` (count binding, negative binding and word forms), `tests/unit/test_missing_object_placement.py`, and the count sentence at `docs/architecture.md:42` if its wording changes.

## Fix list

All items except T5 change wrong-authorization behaviour. Each one needs a tracked end-to-end row that runs `placement_groups` → `parse_placement_reply` → `validate_placement` → `finalize_placements` → `assemble_audit_plan` → `reconcile_audit_plan` and shows no authorization for the hostile form.

- **T1 (R1, P2): possessive count binding.**
  - The defect is in `_bind_group` (the quantity loop, about `:1999-2012`) and `trusted_count` (about `:1853-1860`).
  - Reproduction: ledger `[("count", "his two cups"), ("attribute", "her cup is red")]`, verdicts `(SAT, MISSING)` and proposal `add("her cup")`. The result is `required_total 2` and `edit_authorized True`. The expected result is total 1 or a refusal.
  - Fix: refuse with `placement_count_unestablished` when a counted text carries a possessive or demonstrative determiner that differs from the target identity's determiner. Use the closed determiner classes C2 already has; do not add a new list.
  - Required rows:
    - `his two cups` with `her cup` is refused;
    - `her two cups` with `her cup` still counts 2;
    - `two cups` with `her cup` behaves as before (record the outcome you observe);
    - C02 and C05 stay authorized.
- **T2 (R-B): homoglyph NEGATIVE.**
  - Reproduction: NEGATIVE `without any cуps` (Cyrillic `у`) does not conflict with `cup`, so `two cups` authorizes 2.
  - Fix: the negative-binding conflict check must fail closed. When a NEGATIVE text has a letter outside the Basic Latin range after NFKC and casefold, and the group cannot be proven free of conflict, the group refuses with `placement_count_unestablished`.
  - Keep this scoped to the check against NEGATIVE requirements. It must not refuse ordinary non-ASCII text in other requirement types.
  - Rows: Cyrillic, Greek and full-width forms in NEGATIVE are refused; an ASCII NEGATIVE about an unrelated object still authorizes.
- **T3 (N2): numerals that NFKC rewrites.**
  - `2²` becomes `22`, and `two cups Ⅹ` with target `cup x` counts 2, because the residual-quantity check in `_count_phrase` reads only the normalized text.
  - Fix: run the residual-quantity and numeric-character check on the raw text as well. Use the same `_carries_quantity` raw-and-normalized rule as Attempt 6 V1.
  - Rows: superscript, subscript, circled and Roman-letter forms in COUNT, ENTITY and target text.
- **T4 (N4): compounds of closed irregular plurals.**
  - `grandchildren`/`grandchild` and `schoolchildren`/`schoolchild` fall outside the exact lookup in `_IRREGULAR_PLURALS`, so a count plus a singular attribute adds 3.
  - Fix: let a word that ends with a listed irregular plural map through that entry, keeping its prefix. Use a minimum prefix length or an equivalent bound so that unrelated short words cannot match.
  - Words outside the list (`dice`, `cacti`) stay a recorded residual unless they refuse safely at no cost.
  - Rows: both compounds, and one control showing an unrelated word is not remapped.
- **T5 (N2 and N3 from the A9 Opus review, P3): add tracked test rows only.**
  - A hostile `his cup`/`her cup` pair that goes through finalize with decisions.
  - A `men`/`man` row that kills the surviving `-men` mutant (`>= 3` to `> 3`).

## Out of scope (recorded residuals, unchanged)

- Over-refusals, which are safe: N-C compound targets (`soda can`), vocabulary nouns (`till`, `still`), pronoun-only requirements and N6 `these children`.
- N-A open-class negatives inside a certified slot.
- The `box`/`boxe` pair and the N5 no-count triangle, which need a non-noun from the model.
- N7 false friends.
- Decision 126 stays unchanged.

## Configuration impact

**None for Attempts 1-3.** Attempt 4 changes `placement_planning.max_placements_per_audit` (schema bound and both example profiles); see the Attempt 4 Configuration impact.

The determiner classes, the closed irregular-plural list and the prefix bound are protocol-bound grammar constants (AGENTS.md section 5, allowed literals). The handoff must classify each new or changed literal in the audit table.

## Acceptance criteria

- T1-T4 are fixed with the rows listed above. T5's rows exist and kill the stated mutant.
- The C02 and C05 positive paths still pass end to end (C05 says "children").
- ruff, `ruff format --check`, flake8 and mypy (as configured in `pyproject.toml`) are clean.
- `tests/unit/test_missing_object_placement.py` and `tests/unit/test_observation_audit.py` run once at the end, serially.
- 4-6 targeted copied-tree mutants on the T1-T4 lines, with the import origin asserted, focused tests only and at most 2 workers.
- The manifest is frozen at `<worktree>/.tmp/c2r/reports/candidate-manifest.json` as `{"base", "branch", "entries": {path: sha256}}`.
- A residual you choose not to close gets a one-line reason in the record. It is not a failure.

## Constraints

- Never open `.secrets/`. No GPU, network, providers, Gemini or installs. No commit or push.
- Stay inside the worktree. Disable user site packages and assert the `image_correction` import origin.
- Keep scratch inside `.tmp/c2r/scratch/`. Your sandbox cannot delete recursively, so list the scratch paths in your reply. Stop every process you start.

## Attempt record

### Attempt 1 task handoff (copied from AGENT_TASK_TEMPLATE.md)

- **Task name:** R2 C2R.
- **Responsible role:** Implementer; assigned GPT-6.1 Sol, tier 2, attempt 1.
- **Reasoning effort and reason:** Assigned high; authorization-sensitive bounded grammar changes.
- **Preloaded skills:** Read `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md` during discovery.
- **Objective:** Close T1-T4 conservatively and add T5 tracked controls.
- **Current status:** IMPLEMENTING; base `3694bef`, branch `c2r-20261003`, initially clean.
- **What was already done:** Read the brief, rules, lessons, architecture and cited C2 review evidence; inspected binding, grammar, word forms and end-to-end helpers.
- **Scope and affected files:** Runtime and placement tests; task record. PM owns integration documents and independent review.
- **Expected output:** Bounded fixes, tracked regression rows, checks, copied-tree mutants and frozen manifest.
- **Acceptance criteria:** This brief's acceptance criteria, subject to best-effort decision 129.
- **Constraints and security cautions:** Worktree only; canonical read-only venv; no secrets, network, GPU, installs, commit or push; serial focused pytest.
- **What must not be repeated:** Historical sweeps and unrelated mutants; full suite in a worktree.

#### Configuration impact

**None:** Changes affect deterministic count/negative/identity grammar only. No service/backend, schema, profile, model/provider, device/resource/concurrency, inference/geometry, retry/deadline, storage or lifecycle setting changes. Existing determiner classes and error codes are reused. Compound irregular forms will be opt-in for refusal comparisons only, with a protocol-bound minimum prefix; they cannot establish new count, target or host authority. Unicode raw-token checks retain existing single-cardinal normalization while refusing hidden residual quantities.

#### Implementation plan

1. T1: reject identity-bearing count determiner mismatches in `trusted_count`, re-used by planning and reply validation.
2. T2: after explicit NEGATIVE conflicts, refuse uncertain non-Basic-Latin letters in normalized NEGATIVE text only.
3. T3: retain raw count tokens for residual-quantity checks; reject compound rewritten numeric cardinals; certify raw target/ENTITY slots before NFKC erases numeric evidence; pass raw requirement text to `trusted_count`.
4. T4: extend closed irregular suffix forms with a minimum prefix only in `_shares_word` and `_same_object` refusal comparisons. Preserve ordinary `_word_forms`, `_named_in`, count and host acceptance semantics.
5. T5: add hostile determiner decisions through finalize and the exact `men` boundary control.
6. Run one final serial focused suite, static checks, a copied-source baseline and six focused mutants; self-review all dimensions and freeze every changed-file hash. Record residuals and scratch cleanup paths.

#### Changes and finding disposition

| Finding | Disposition | Fix or residual reason |
|---|---|---|
| T1 / R1 ownership count | fixed | `trusted_count` refuses an identity-bearing count lead different from the target determiner, using existing closed classes. `his two cups` / `her cup` refuses; `her two cups` / `her cup` and bare `two cups` / `her cup` retain total 2 and authorization. A bare target against an owned count also refuses. |
| T2 / R-B NEGATIVE homoglyph | fixed | Existing normalized explicit conflict runs first; otherwise a non-ASCII alphabetic character in normalized NEGATIVE text refuses with count unestablished. Cyrillic and Greek refuse; full-width cups retain the existing explicit negation conflict. ASCII unrelated plates authorize. Non-ASCII ATTRIBUTE control authorizes. |
| T3 / N2 numeric rewrites | fixed | `_count_phrase` checks raw residual tokens as well as normalized residuals, refuses mixed compatibility-numeric cardinals, and receives raw ledger text. `_certified_nominal` rejects raw quantities before normalization in target and ENTITY slots. Single superscript/circled/full-width cardinal behavior remains covered by existing positives. Old `2² cats -> 22` expectation is corrected to None. |
| T4 / N4 closed-list compounds | fixed conservatively | Prefix-preserving irregular suffix forms are enabled only by refusal comparisons (`_shares_word`, `_same_object`), with minimum prefix 3. Grandchildren, schoolchildren and boundary-length godchildren pairs refuse before placement and through hostile reply reconciliation. No new count, target or host acceptance is introduced. |
| T4 outside-list `dice` / `cacti` | residual | No closed-list entry or unambiguous suffix rule establishes these pairs; expanding the lexicon is outside the bounded assignment. |
| T5 / N2 finalize determiner | fixed (tracked row) | Both caller-built `his cup` / `her cup` groups validate independently, then finalize refuses the pair; reconciliation authorizes nothing. |
| T5 / N3 men boundary | fixed (tracked row) | `men` / `man` count and pair row kills the exact `>= 3` to `> 3` mutant. |

The listed out-of-scope over-refusals, open-class predicates, `box`/`boxe`, no-count triangle, false friends and decision 126 remain unchanged. Compound matching does **not** change `_named_in`, `_same_word`, `_phrase_ends_with` or `trusted_count` acceptance. The new matcher options default to the old exact-list behavior; only refusal callers opt in.

#### Exact environment and commands

- Windows AMD64; Python 3.12.10; canonical read-only interpreter and pip origin verified. Versions: pip 25.0.1, pytest 9.1.1, Ruff 0.16.7, Flake8 7.3.0, mypy 2.3.1, Hypothesis 6.168.3.
- `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH=<root>/src` (copied tests use `<copy>/src` plus the task plugin directory); TMP/TEMP/TMPDIR `<root>/.tmp/c2r/scratch/tmp`; mypy cache `<scratch>/mypy`.
- Canonical `python -m ruff check src tests scripts --no-cache`; `python -m ruff format --check src tests scripts --no-cache`; `python -m flake8 src tests`; `python -m mypy`. After the test-only correction, only that changed test file was rechecked by all three applicable tools; runtime/static results were reused.
- Final focused command: canonical `python -m pytest tests/unit/test_missing_object_placement.py tests/unit/test_observation_audit.py -q -p no:cacheprovider -p origin_plugin -o pythonpath=<root>/src --rootdir=<root> --basetemp=<scratch>/basetemps/focused-final`. `origin_plugin` asserts package/module origins and redirects the `project_tmp` fixture into `<scratch>/fixtures/<run>`. No `-n`; one pytest process at a time.
- Copied-tree control: same pytest options with `-k c2r_`, root and pythonpath `<scratch>/copy`, basetemp `<scratch>/basetemps/mutant-control`. Source/test bytes were refreshed from the final candidate, hash-checked, and restored after each mutant.
- Mutants: same copied-tree command with the selection below and distinct basetemps. Full argv and failures are preserved in each named report log. The harness scripts are preserved in `.tmp/c2r/reports/` for review.
- Generated sibling probes: canonical `python .tmp/c2r/scratch/properties.py`, `PYTHONPATH=<root>/src;<root>`, `HYPOTHESIS_STORAGE_DIRECTORY=<scratch>/hypothesis`. Three real composition properties use `derandomize=True`, `database=None`, `deadline=None`, `max_examples=60`; finite domains are 36 determiner pairs, 54 numeric combinations and 15 negative spellings. This is unit/contract evidence, not live evidence.
- Freeze/verify: canonical `python .tmp/c2r/scratch/freeze.py`; then canonical `python D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/pm-scripts/verify_any.py <root> .tmp/c2r/reports/candidate-manifest.json`. Manifest base `3694bef`, branch `c2r-20261003`; every Git-changed file plus owned stable reports is hashed. The externally created active `a1-run.log`, scratch, the manifest itself and its verification log are excluded.

#### Checks and mutation evidence

| Check | Result | Evidence / class |
|---|---|---|
| Environment and import origin | passed | `environment.log`; canonical interpreter/pip, user site disabled; package/module origin asserted in each pytest process |
| Ruff / formatting / Flake8 | passed | `ruff.log`, `format-check.log`, `flake8.log`; final test-only delta logs; static |
| mypy | passed, 155 source files | `mypy.log`; static |
| Final focused suite | 981 passed, 7.64 s | `focused-final.log`; unit/mock_contract; includes C02 and C05 children positives |
| Final copied-source control | 29 passed | `mutant-control.log`; unit/mock_contract |
| Generated sibling properties | all three passed | `properties.log`; unit/mock_contract, deterministic finite domains |
| m1 determiner mismatch disabled | killed: 3 failures | `-k c2r_count_identity`, `m1-determiner.log` |
| m2 unknown NEGATIVE letters disabled | killed: 2 failures | `-k c2r_negative`, `m2-negative.log` |
| m3 rewritten-cardinal guard disabled | killed: 3 failures | `-k c2r_raw_numeric`, `m3-numeric-cardinal.log` |
| m4 raw residual-quantity guard disabled | killed: 1 failure | `-k c2r_raw_numeric`, `m4-raw-residual.log` |
| m5 compound forms disabled | killed: 4 failures | `-k c2r_compound`, `m5-compound.log` |
| m6 historical men boundary `>=` to `>` | killed: 1 failure | `-k c2r_men_man`, `m6-men-boundary.log` |
| Diff whitespace / synchronized rules | passed | `git diff --check`; unchanged AGENTS.md and CLAUDE.md have identical SHA256 `77abab7a...2372` |
| Manifest integrity | verification log is final authority | `.tmp/c2r/reports/verify.log`; no candidate edits after freezing |

#### Failed preparation checks and process gaps (not hidden)

- The first harness used `parents[4]`, attempting a directory creation above the worktree. The sandbox denied it before any write. Fixed to `parents[3]` with an explicit CWD/root assertion; no outside artifact was created.
- Initial copied baseline: 23 passed / 4 ENTITY fixture failures. Repeated overlapping excerpts in the prompt made those ledgers incomplete before assembly. Reused the existing helper pattern that does not duplicate a contained ENTITY span; corrected baseline 27 passed.
- Initial final-suite preparation: 954 passed / 1 failed / 24 errors. One old row encoded the exact T3 defect (`2² -> 22`); corrected to None. The 24 errors were missing basetemp parent, fixed in the harness. Final changed bytes passed 981 tests. Original logs are retained, not presented as passes.
- Mutation script's first launch failed before any tests because importing the command runner indexed a missing argv. Added a guarded mode lookup; final serial control and all six mutants completed with restored source hashes.
- Initial `ruff format` omitted `--no-cache`, creating a 558-byte `.ruff_cache` at the worktree root. Final cleanup inspection verified containment and absence of reparse points, then moved this owned cache into `<scratch>/ruff-cache` without deleting anything. The first seal verified 32 entries / bad 0; only this administrative note and cleanup inventory changed before the final reseal. Runtime and test bytes did not change; no redundant tests were run.
- Canonical parent AGENTS.md differs from this worktree and includes decision 130. Its cross-family pre-mortem was not performed before code; no available Claude review capability was used, and no retroactive pre-mortem is claimed. Hypothesis is installed canonically but absent from this worktree's `requirements-dev.txt`; generated scratch probes ran without installs. Promotion to tracked dependency-backed property tests and independent cross-family review remain PM-owned. This procedural gap does not relabel the CPU checks as acceptance.
- Lesson for PM acceptance: task harnesses should assert root containment before directory creation, create basetemp parents, tolerate module imports without argv, and preserve contained excerpt coverage. Runtime needed no workaround or relaxed validation.

## Completion report

- **Work completed:** Runtime fixes T1-T4 and 29 tracked C2R rows (T5 included) in the placement test module; one old wrong-numeric expectation corrected. Detailed plan and evidence are in this Attempt record.
- **Result and evidence:** All scoped final static/focused checks pass; 6/6 mutants killed; three bounded generated sibling properties pass. Manifest and cited stable reports are frozen for fresh independent review.
- **Important changes and reasons:** Compound forms are refusal-only to meet the no-expanded-authorization constraint. Raw numeral checks preserve existing supported single-cardinal forms and reject concealed quantities. Existing error codes and determiner vocabulary are reused.
- **Problems, risks and remaining work:** Finite English grammar residuals remain, including `dice`/`cacti`; process gap under later parent decision 130 is recorded above. PM owns accepted documentation/state updates, dependency-backed properties and integration. This is Windows CPU unit/contract evidence, with no model quality or performance qualification.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Identity-bearing count leads; reused `_NOMINAL_DETERMINERS - _ARTICLES`; prefix slice length 1 | None: existing closed grammar | Mismatched determiner returns no trusted total | None: no profile setting | `test_c2r_count_identity_determiner_reconcile` (mismatch, same, absent lead and bare target) | protocol-bound |
| Non-Basic-Latin NEGATIVE letter guard; NFKC/casefold, `isalpha`, `isascii` | None: unresolved negative binding cannot grant permission | Unknown normalized alphabetic letters fail closed; known conflicts keep existing refusal | None: no profile setting | `test_c2r_negative_non_latin_letters_reconcile`, `test_c2r_non_ascii_attribute_does_not_trigger_negative_guard` | safety-bound |
| Raw and normalized residual numeric/quantity check; reused period `.` and NFKC literals | None: closed count grammar | Both raw and normalized residuals must be quantity-free | None: no profile setting | `test_c2r_raw_numeric_slots_reconcile`; m4 Roman suffix kill | protocol-bound |
| Raw cardinal compatibility bound 1; decimal concatenation vs compatibility numeric concatenation | None: cardinal token grammar | A multi-character rewritten numeric token must consist of decimal digits | None: no profile setting | `test_c2r_raw_numeric_slots_reconcile`; existing `test_a7_numeric_classes_reconcile`, full-width cardinal positives; m3 kill | protocol-bound |
| Raw nominal quantity certification in target and ENTITY slots | None: certified nominal grammar | `_carries_quantity(raw)` rejects before NFKC can erase evidence | None: no profile setting | `test_c2r_raw_numeric_slots_reconcile`, `test_c2r_raw_entity_numeric_evidence_is_not_erased_by_count_tail` | protocol-bound |
| Compound irregular minimum prefix `_IRREGULAR_COMPOUND_MIN_PREFIX = 3` | None: bounded closed-list compound comparison | At least three prefix letters; preserve prefix and closed singular suffix | None: no profile setting | `test_c2r_compound_irregular_pair_reconcile` (grand, school, god boundary), `test_c2r_compound_forms_only_refuse_and_have_a_prefix_bound` (police control) | protocol-bound |
| `compound_irregular=False` default, `True` only for refusal calls | None: matching authority boundary | Existing count, target and host acceptance retain exact forms; new matches only detect conflicts/ambiguity | None: no profile setting | `test_c2r_compound_forms_only_refuse_and_have_a_prefix_bound`; caller self-review and m5 kill | safety-bound |
| Reused COUNT_UNESTABLISHED, CONFLICTS_WITH_NEGATION, TARGET_AMBIGUOUS codes; None refusal sentinel | None: existing placement protocol | Planning and hostile reply revalidation reach non-authorizing review | None: no schema/profile change | All C2R reconciliation rows; `test_c2r_hostile_possessive_pair_with_valid_decisions_reconcile` | protocol-bound |
| Synthetic counts, Unicode strings, determiner/noun fixtures, boxes and finite generated domains | Test fixtures only | Labelled unit/contract evidence; no external call | Test-only | Final 981 tests and copied control 29; all six mutant kills | test-only |

No configurable, artifact-bound or defect literal is newly retained. Existing suffix lengths, the unchanged men boundary, literal booleans governing parser control flow and existing normalized grammar tokens keep their protocol/safety classification above. No material deployment default, ignored setting, schema, example, profile, device or lifecycle value changed.

### not_run and cleanup

- **not_run:** full suite, CI, Linux execution, live Qwen/SAM/editor inference, GPU, providers, cloud/network, performance/visual review, installs, commit and push (outside scope or prohibited).
- **not_run:** historical grammar sweeps and unrelated mutants (no changed target); independent fresh Sol 6.1 and Opus 5.5 reviews, formal pre-mortem and tracked Hypothesis adoption (PM-owned, limitations above).
- Every started pytest/static/probe process completed; no server or background worker was started. Generated replies are labelled doubles, never live inference.
- **Scratch to delete:** `<root>/.tmp/c2r/scratch/` only: `copy/`, `basetemps/`, `fixtures/`, `mypy/`, `ruff-cache/`, `tmp/`, optional `hypothesis/`, and task-owned harness scripts. The brief explicitly prohibits recursive deletion in this sandbox; no deletion workaround was attempted. Inventory: 680 files, 190,959,332 bytes, no links/junctions; reclaimed **0 bytes**. Keep cited reports and the manifest. Leave the externally created `reports/a1-run.log` to its owner. No `.tmp/tests` redirect is used.
- At PM acceptance, update the architecture count paragraph with raw residual/cardinal rules, count ownership checks and refusal-only compound matching; update centralized plan/status/context once. Preserve decision 126 and the recorded finite-vocabulary limitations.

## Handoff

- **Current status:** REVIEWING. Implementation attempt 1 complete; ready for independent review, not release acceptance. Branch `c2r-20261003`, base `3694bef`; three Git-changed files, no commit or push.
- **What was already done:** T1-T4 bounded fail-closed fixes, T5 tracked rows, complete configuration/literal audit, 981 passing focused tests, 6/6 mutant kills, deterministic generated sibling probes and frozen manifest/report evidence.
- **What the next agent must do:** Verify the manifest first; fresh Sol 6.1 and Opus 5.5 review the delta and recorded procedural gap, then PM triages, updates accepted docs/state and removes owned scratch. Scope any property dependency adoption explicitly.
- **What must not be repeated:** The final 981-test run or static checks on identical bytes, historical sweeps, the six completed mutants without a changed target, full suite in this worktree, live calls, publishing or any authorization-expanding matcher change.

## Attempt 2

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name:** R2 C2R Attempt 2, final Sol implementation attempt.
- **Responsible role:** Implementer; assigned GPT-6.1 Sol, tier 2, attempt 2 of 2.
- **Task difficulty and assigned model:** Moderately hard, high-risk authorization; user assignment, no additional agent spawned.
- **Reasoning effort and reason:** Authorization-sensitive class closure; actual effort setting is not exposed by this host.
- **Preloaded skills:** Repository config-audit and handoff-report checklists read; both first reviews serve as the existing cross-family attack catalogue, not a retroactive pre-mortem.
- **Objective:** Close all PM-triaged G1-G4 classes under decision 130, preserving C02/C05 and prior T3/T5 fixes.
- **Current status:** IMPLEMENTING; base 1011380, existing uncommitted Attempt 1 delta retained.
- **What was already done:** Read rules including decision 130, parent rules, onboarding indexes, lessons, Attempt 1, both reviews, grammar/binding/finalize paths, regression helpers and environment/check configuration.
- **Scope and affected files:** observation_audit.py, test_missing_object_placement.py and this task record. PM owns accepted central docs/state.
- **Expected output:** Class fixes, tracked deterministic Hypothesis invariants, G4 sibling rows, four to six focused copied-tree mutant kills, checks and verified manifest.
- **Acceptance criteria:** User's G1-G4 list and gates; no remaining wrong authorization accepted as a residual.
- **Constraints and security cautions:** Worktree only, canonical read-only venv, no secrets/network/GPU/install/commit/push; serial pytest and project-local scratch.
- **What must not be repeated:** Unchanged historical checks/mutants, worktree full suite, live inference, publication; Attempt 1 fixed claims for T1/T2 were partial per first reviews.

### Configuration impact

**None:** This changes only deterministic authorization grammar and refusal predicates, not any service/backend, schema, example/profile, model/provider/path/device/resource/concurrency/inference/deadline/storage/lifecycle setting. Existing determiner classes and placement error codes are reused. The new head-prefix distinctness bound is a named protocol-bound parser constant (2 letters), not a deployment choice. Unicode category certification and identity agreement are safety-bound; new test settings and generators are test-only. No dependency changes or installs: use the existing Hypothesis dependency/profile.

### Implementation plan and invariants

1. G1: collect identity determiners before the matched nominal from every grouped trusted requirement and every bound count; require agreement with the target. Uncertified genitives refuse. Model spelling alone cannot witness identity.
2. G2: certify NFKC text before negative non-conflict, rejecting non-ASCII L/M/N/C categories and default-ignorables; preserve P/S/Z and non-NEGATIVE scope.
3. G3: both planning and finalize require positive bounded head distinctness: no supported word-form relationship and divergence before a shared two-letter prefix. Unbound count/identity nominals with unresolved relation to the target refuse; unbound contaminated COUNT always refuses. Extra refusal rules cannot establish count/target/host authority.
4. G4: track two-NEGATIVE rows, compound no-count/both-order rows, mixed-case/full-width identities. Add deterministic 300-example tracked properties per class, including outside-list morphology.
5. Self-review, static gates, four to six serial changed-line copied-tree mutants with import assertions, then run the two focused files once at the end; record results and refreeze base 1011380.

### Completion report

Attempt 2 implementation and self-review complete; **REVIEWING**, ready for the final independent delta review, not release acceptance. Attempt 1 T1/T2 were partial as proven by the first reviews; their earlier author dispositions are superseded below. The outside-list wrong authorization is closed by bounded refusal, not retained as a residual. Three tracked files changed; no commit or push.

| Class | Invariant | Disposition and whole-class fix |
|---|---|---|
| G1 / Opus F1 | Every identity-bearing determiner in grouped trusted text and bound counts agrees with the target and the other trusted witnesses; model output cannot be the only identity witness. | **fixed**: `_identity_agrees` checks each matching nominal occurrence in every grouped requirement and every bound count. NFKC/casefold preserves the closed determiner classes. Token-separated genitive suffixes and uncertified Unicode before the nominal refuse instead of losing owners; genitive targets remain outside the nominal grammar. Articles/bare text carry no owner. |
| G2 / Opus F2, Sol F1 | A NEGATIVE with non-ASCII L/M/N/C after NFKC, or default-ignorable evidence, cannot prove no conflict. | **fixed**: `_uncertain_unicode` certifies NFKC before casefold (casefold can erase letter evidence), and preserves default-ignorables. Every NEGATIVE is checked. Explicit conflicts retain their code; other uncertain text yields count-unestablished. P/S/Z remain allowed. The NEGATIVE guard itself remains NEGATIVE-only. |
| G3 / Sol F2, Opus R-1 | ADD totals need provable bindings; unbound quantity/identity subjects must be positively distinct, never merely unmatched. | **fixed conservatively**: `_proven_distinct` requires certified heads, no supported number-form relationship and divergence before a shared two-letter prefix. Both planning and finalize refuse unresolved ADD pairs. `_bind_group` checks unbound count-bearing and ENTITY/ATTRIBUTE/IDENTITY/RELATION subjects. Contaminated COUNT or other quantity-bearing text refuses before parsing, including non-ASCII controls accepted by whitespace splitting. |
| G4 / Opus N1 | Tracked rows cover all NEGATIVEs, symmetric compound matching and normalized identities. | **fixed**: two-NEGATIVE rows in both orders, no-count/count compound properties in both directions, mixed case/full-width identity siblings, direct casefold count authority, and genitive properties. M1/M2/M3 now die. |
| Prior T3/T5 | Raw numeric evidence cannot be normalized into hidden quantities; finalize keeps hostile identity/men rows. | **retained and passing** in the final focused suite; no unrelated mutant replay. |

**Bounded G3 choice and limits:** N=2 is protocol-bound, not a lexical equivalence claim. It covers dice/die, cacti/cactus, short compounds such as exwives/exwife and generated unsupported suffix pairs without growing the approved lexicon or establishing new count/host authority. Heads with a common two-letter prefix may over-refuse even when genuinely distinct. The head of an unbound subject is used only for refusal distinctness, so an unrelated `two-story house` remains distinct from a balcony; this does not certify the modifier as an object count. A single ADD with no unresolved outside requirement retains its existing default-one behavior. This is bounded English grammar, not universal morphology or semantic quality proof. C02/C05 stay authorized on their labelled synthetic paths.

### Tracked properties and sibling sweep

Every property below uses exactly `@settings(max_examples=300, database=None, deadline=None, derandomize=True)`. Final results are part of `a2-focused-final.log`; 300 is the configured bound per property, not a claim of 300 unique linguistic cases.

| Tracked property | Domain/invariant | Final result |
|---|---|---|
| `test_c2r_g1_identity_triples_property` | Independent trusted requirement/count/target determiners from all closed classes; ENTITY/ATTRIBUTE; independently varied normal/upper/mixed/full-width forms; mismatches refuse, direct count authority agrees. | PASS |
| `test_c2r_g1_every_grouped_requirement_property` | Two grouped trusted requirements, independent owners and target/count identity; every witness agrees. | PASS |
| `test_c2r_g1_genitive_property` | Random ASCII owners, seven apostrophe forms, four normalization styles; no owner-erasing ADD. | PASS |
| `test_c2r_g2_negative_unicode_property` | Random non-ASCII L/M/N/C surviving NFKC inserted at every forbidden-word position; no authorization. | PASS |
| `test_c2r_g3_contaminated_count_property` | Same random categories/positions in an outside COUNT; never authorizes default one. | PASS |
| `test_c2r_g3_unlisted_plural_property` | Random 2-8-letter stems, unsupported Latin-like/-ife endings, both orders and four styles; an authorized sum never exceeds the count. | PASS |
| `test_c2r_g4_compound_symmetry_property` | Random 3-8-letter prefixes, every closed irregular suffix, both orders with/without count; symmetric matcher and end-to-end refusal. | PASS |

The Unicode properties assert UTF-8 ledger rejection for lone surrogates (Cs); other code points execute all six stages. A harmless affirmative/negative suffix keeps inserted whitespace controls inside the source excerpt rather than allowing prompt trimming to remove the evidence. Deterministic siblings cover owner reversal, ENTITY through properties, this/those and my/their, all reported invisible/mark/control characters, both NEGATIVE orders, genitive punctuation, dice/cacti/exwives in both orders and a single-proposal variant, P/S/Z controls, and prior T3/T5 rows. The two legacy ENTITY quantity-obfuscation rows now expect safe refusal instead of default one; this follows the new owner-prefix certification rule.

### Checks and exact commands

All commands use `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; TMP/TEMP/TMPDIR=`<worktree>/.tmp/c2r/scratch/tmp`, Hypothesis storage=`<worktree>/.tmp/c2r/scratch/hypothesis`, mypy cache=`<scratch>/mypy`. The origin plugin resets Hypothesis storage after conftest's default and asserts both package and observation module origins in every pytest process; copied-tree runs additionally set `-o pythonpath=<copy>/src`. No `-n`; one pytest process at a time.

`python .tmp/c2r/scratch/a2_run.py checks` expands to the static commands below; `final` expands to the focused pytest command. The preserved harness copies under reports record exact argv and environment setup.

| Check | Actual command | Final evidence/result |
|---|---|---|
| Environment/API existence and signatures | `python .tmp/c2r/scratch/a2_environment.py` | `a2-environment.json`: interpreter/pip/import/temp containment asserted; Hypothesis 6.168.3, pytest 9.1.1, Ruff 0.16.7, Flake8 7.3.0, mypy 2.3.1, Python Unicode 15.0.0. Local `characters`, `settings`, Unicode API signatures and Hypothesis storage return type inspected; no install. |
| Ruff | `python -m ruff check src tests scripts --no-cache` | PASS; `a2-ruff.log` |
| Format | `python -m ruff format --check src tests scripts --no-cache` | PASS, 388 files; `a2-format-check.log` |
| Flake8 | `python -m flake8 src tests` | PASS; `a2-flake8.log` |
| mypy, configured scope | `python -m mypy` | PASS, 155 source files; `a2-mypy.log` |
| Final two focused files, serial | `python -m pytest tests/unit/test_missing_object_placement.py tests/unit/test_observation_audit.py -q -p no:cacheprovider -p origin_plugin -o pythonpath=<worktree>/src --rootdir=<worktree> --basetemp=<scratch>/basetemps/focused-final` | **1048 passed in 18.15 s**, no skip/error/failure; `a2-focused-final.log`. Seven properties and C02/C05 included. Unit/contract doubles only. |
| Diff/rules consistency | `git diff --check`; SHA256 AGENTS.md and CLAUDE.md; `git diff 3694bef 1011380 -- src/image_correction/observation_audit.py tests/unit/test_observation_audit.py` | PASS; rules byte-identical; no intervening base changes to those runtime/test paths. Prior review no-new-authorization evidence remains historical; current code-path self-review finds refusal-only deltas. |
| Frozen candidate | `python .tmp/c2r/scratch/a2_freeze.py` | Base 1011380, branch c2r-20261003; SHA256 closure verified after record completion, see `a2-verification.json`. |

**Interim outcomes (not hidden):** first property development run found U+0085 COUNT acceptance and trailing-excerpt trimming; fixed by pre-parse quantity certification and an internal suffix in the property fixtures. Initial Ruff found import ordering and a nested-if issue; fixed. The pre-final broad focused run was **5 failed, 1019 passed, 24 setup errors** (`a2-focused-pre-final.log`): three C02 regressions from certifying a quantity modifier instead of its head, two obsolete ENTITY residual expectations, and a missing scratch basetemp parent in the harness. All corrected; the final full focused run is on changed bytes and is the sole passing broad run of the final candidate. Initial environment-report code assumed Hypothesis StorageDirectory was a Path; inspected installed source and corrected the harness to `.path`. No runtime API was affected.

### Copied-tree mutants

`python .tmp/c2r/scratch/a2_mutants.py` and the documented `resume`, `genitive-delta`, `head-delta` modes operate only on explicit copied src/tests/configs/prompts/contracts roots; no links/junctions are copied. Module bytes are restored and verified after each run, even on runner failure. Six distinct changed-line mutants, all killed by tracked assertions, with asserted copied import origins. No new historical T3/T5 mutant replay.

| Mutant | Changed behavior and focused selection | Final outcome |
|---|---|---|
| M1 | NEGATIVE uncertainty guard examines only `forbidden[-1:]`; `c2r_g2_every_negative` | KILLED: 12 failed, 12 passed |
| M2 | Compound forms on only one side of `_same_object`; `c2r_g4_compound_symmetry_property` | KILLED: 1 property failed, shrunk aaa + child/children, reverse comparison |
| M3 | Remove casefold from T1 `count_words`; `c2r_g1_casefold_count_authority` | KILLED: 2 failed, 2 passed. Initial end-to-end sibling selection survived 20 rows because the new trusted-text gate independently masks the defect; added the direct public-API regression, then reran only M3. |
| M4 | Remove grouped trusted-owner agreement, leaving model/count-only ownership; `c2r_g1_trusted_owner_siblings` | KILLED: 16 failed, 4 passed; rerun once after genitive-prefix implementation changed. |
| M5 | Unicode guard covers only L, losing non-default-ignorable marks/controls; `c2r_g2_every_negative or c2r_g3_contaminated_count_property` | KILLED: 7 failed, 18 passed |
| M6 | Remove the two-letter prefix distinctness condition; `c2r_g3_unresolved_identity_siblings` | KILLED: 6 failed; rerun once after refusal-subject head extraction changed to restore C02. |

M1/M2/M3/M5 results were reused after unrelated region changes: their mutated predicates and selected property/assertion paths are unchanged. `a2-mutants.json` records the exact per-mutant source hashes; it does not claim every mutant used one identical whole-file hash. The copy is finally restored to the final runtime hash. Reports contain exact commands and failure assertions, not only runner labels.

### Configuration audit

No operational setting/profile was added or changed. No configurable row needs a non-default override test because all retained values below are parser protocol, safety or test constants. Deployment, artifact, resource, concurrency, geometry, inference, deadline, storage and lifecycle inventories are unchanged. This audit includes the retained Attempt 1 delta.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Closed identity determiners/articles, NFKC/casefold, first-token/slice boundaries | None; existing grammar | `trusted_count`, `_identity_agrees`, `_target_identity` | None; no deployment default | G1 triple/grouped properties, casefold authority and styled sibling rows | protocol-bound |
| Every trusted grouped/count owner agrees; separated genitive suffix `s` and unknown pre-nominal Unicode refuse | None; authorization boundary | `_identity_agrees`, `_bind_group` | None | G1 properties including generated genitives | safety-bound |
| NEGATIVE certification: non-ASCII L/M/N/C; ASCII/category predicates; default-ignorable evidence | None; negative boundary | `_uncertain_unicode`, every forbidden index | None | G2 Unicode property, 24 two-negative rows, P/S/Z and ATTRIBUTE controls | safety-bound |
| Named default-ignorable code point ranges | None; Unicode grammar property | Inclusive range/ordinal certification on raw plus normalized text | None | G2 invisible rows including Hangul filler; Unicode properties | protocol-bound |
| Raw residual tokens, final period, cardinal length 1 and decimal multi-character gate | None; count grammar | `_count_phrase`, `_carries_quantity` on raw/normalized forms | None | Prior tracked raw-numeric slots/cardinals in focused suite | protocol-bound |
| Raw nominal quantity certification before normalization | None; nominal grammar | `_certified_nominal` | None | Prior target/ENTITY numeric rows in focused suite | safety-bound |
| Compound suffix floor 3 and existing irregular map | None; refusal morphology | `_word_forms` | None | Prior prefix boundary row; G4 generated symmetric compounds | protocol-bound |
| `compound_irregular=False` default / explicit True only in refusal callers | None; authority boundary | Acceptance `_named_in`, count and host matching retain original forms | None | Compound-only-refuse row and G4 property | safety-bound |
| Distinct-head prefix length 2 and subject/head slices | None; bounded refusal grammar | `_proven_distinct`, `_requirement_nominal`; normalized certified head comparison | None | G3 unsupported morphology property, dice/cacti/exwives and C02/C05 positives | protocol-bound |
| Unbound count/identity subject checks; quantity Unicode certification before parsing | None; authorization boundary | `_bind_group`, planning and finalize | None | G3 contaminated COUNT property; unsupported single/multiple proposal rows | safety-bound |
| Existing PlacementCode results, booleans/None/empty collections and slot/index boundaries | None; existing protocol | Refusal propagation through all six stages | None | End-to-end authorization helper plus existing failure rows | protocol-bound |
| Property settings (300, database=None, deadline=None, derandomize=True), generator sizes/styles/fixtures/synthetic boxes | Test-only | Hypothesis 6.168.3 and tracked labelled doubles | Test-only | Seven tracked properties, focused suite, copied-tree mutant kills | test-only |

No unclassified literal, configurable/artifact-bound addition, ignored setting, hidden material deployment default or defect is retained in the changed path.

### Self-review, remaining work and cleanup

Self-review covered all G1-G4 criteria, binding/quantity identity, Unicode and normalization, explicit/uncertain negation, unsupported morphology, multi-group duplication and hostile finalization, parser failure propagation, C02/C05/T3/T5 positives and refusals, every audit row/literal, secrets/I/O, platform neutrality, lifecycle and process ownership, tests and docs. All runtime changes only add refusal predicates or widen refusal comparisons; accepted count/host grammar is not widened. No service, network, provider, GPU or server was started. Every validation subprocess completed; no owned running process remains.

**not_run:** full suite/CI (PM-owned, worktrees prohibited); Linux/GPU/cloud/live Qwen/SAM/editor/Gemini/provider, quality/performance (outside scope/prohibited); installs/commit/push (prohibited); historical grammar sweeps and unchanged T3/T5 mutants (reuse existing evidence); fresh independent final reviews and acceptance-time central docs/architecture/status/context updates (PM-owned). No universal semantic or live-quality claim.

Scratch inventory and cleanup evidence are in `a2-cleanup.json`. Retain `<worktree>/.tmp/c2r/scratch/` for PM cleanup: `copy/`, `basetemps/`, `fixtures/`, `mypy/`, `tmp/`, optional `hypothesis/`, and `a2_run.py`, `a2_mutants.py`, `a2_environment.py`, `a2_freeze.py`, `origin_plugin.py`. This task's existing brief forbids recursive deletion in the implementer sandbox; no workaround attempted. **0 bytes reclaimed**. Small evidence/harness copies remain under reports; external owner logs `a1-run.log`/`a2-run.log` are not hashed or altered. The verification output is excluded from its own manifest to avoid circular hashes.

**Lessons for PM acceptance:** category controls can also be whitespace; certify quantity evidence before tokenization. Direct public-parser assertions are needed when an outer safety check masks a surviving mutant. Distinctness operates on heads, while quantity/host acceptance still certifies whole phrases. A pytest basetemp parent must exist even when the custom fixture redirect prevented earlier tests from requesting tmp_path. Append these alongside decision 130 at acceptance; do not rewrite the historical pre-mortem gap.

### Handoff

- **Current status:** REVIEWING; Attempt 2 implementation checks pass, awaiting the second/final independent delta review and PM accept-or-redesign decision. Branch c2r-20261003, base 1011380, no commit/push.
- **What was already done:** G1-G4 fixes, seven tracked bounded deterministic properties, 1048 passing focused tests, clean static checks, six distinct targeted mutant kills, full configuration/literal audit, preserved interim failure evidence and refrozen manifest.
- **What the next agent must do:** Verify the manifest first; review only the triaged findings and changed lines plus own probes; PM makes the final decision under decision 130, updates accepted central docs/state and removes the listed owned scratch.
- **What must not be repeated:** Passing final focused/static checks on unchanged code, superseded reviewer probes now tracked, unchanged historical mutants, worktree full suite, live/provider/GPU calls, secrets access, installs, commit/push, or reclassifying wrong authorization as an acceptable residual.

## Attempt 3 (tier 2, Sonnet 1, redesign)

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name:** R2 C2R Attempt 3, redesign with plan-level allowlist invariants.
- **Responsible role:** Implementer; Sonnet 5.5 (`claude-sonnet-5-5`), agent definition `sonnet-implementer-high`, tier 2, Sonnet attempt 1 of 2 (user decision 132).
- **Difficulty and reason for effort:** Moderately hard, high-risk (edit authorization). Effort high because the redesign decides edit authorization. Skills preloaded: `config-audit`, `handoff-report`.
- **Objective:** Replace the instance-by-instance spelling checks by five fail-closed invariants I1-I5 (single ADD group, closed alphabet, no unbound quantity, positive owner binding, certified source noun phrases), under decision 130. Source of truth: `.tmp/c2r/prompt-a3.md`.
- **Current status:** IMPLEMENTING on base `1011380`, branch `c2r-20261003`, uncommitted Attempt 1-2 delta retained.
- **What was already done:** Read AGENTS.md sections 5, 7, 13, the brief, Attempt 1-2 records, all four reviews, the C2 design summary and the full placement binding, finalize and test code.
- **Scope and affected files:** `src/image_correction/observation_audit.py`, `tests/unit/test_missing_object_placement.py`, this task record. PM owns accepted central docs, `docs/architecture.md:42`, state files and the example-profile value discussed in the risks.
- **Constraints and security cautions:** Worktree only, canonical read-only venv, project-local scratch `.tmp/c2r/a3-scratch/`, no secrets, network, GPU, installs, commit or push; one serial pytest process at a time.
- **What must not be repeated:** Attempt 1-2 per-instance denylists; reviewer probes now tracked; the full suite in a worktree.

#### Configuration impact

**None.** No setting, schema, profile or example changes. `approved_scope` autonomy stays enabled only in dev; production and h200 keep `review_required`. The invariants change only when a plan may be auto-authorized. Every new literal is a protocol-bound grammar constant, a safety-bound invariant or test-only (classified in the audit below). One side effect is reported to the PM, not changed: I1 makes the effective capacity one group, so `placement_planning.max_placements_per_audit` values above 1 (the two example profiles declare 2) only bound a plan that I1 refuses anyway.

### Implementation plan and design

The redesign moves the decision from spelling comparisons between phrases to plan-level allowlists over trusted text. Every rule below fails closed: an unproven text sends the plan to review with `placement_target_ambiguous` (I1) or `placement_count_unestablished` (I2-I5).

- **I1, one ADD group (`placement_groups`).** Proposals are grouped by target identity (NFKC, casefold, one leading article dropped, so `children`/`the children`/`Children` merge). Two or more groups refuse with `placement_target_ambiguous`, after the configured `max_placements_per_audit` bound (`placement_limit_exceeded`) and before binding. No count can be applied twice, so `dice`/`die`, `cacti`, `exwives`, `dogs`/`animal`, `kine`/`cow` and `aices`/`aex` need no spelling relation. `finalize_placements` also refuses every accepted decision when a caller hands it more than one, so a forged second group cannot place.
- **I2, closed alphabet (`_closed_alphabet`).** The raw text and its NFKC form must fully match `[A-Za-z0-9]+(?:'[A-Za-z]+)? ` words separated by single ASCII spaces plus one optional final period. An apostrophe (ASCII or U+2019) is accepted only in a NEGATIVE contraction whose apostrophe-free form is a closed function word (`don't`). Controls, DEL, `?`, hyphen, tab, newline, no-break space, every non-ASCII letter, mark, number and format character, and default-ignorables all refuse. It is applied to every group-bound text, every NEGATIVE, every quantity-bearing text and every outside text that names the target.
- **I3, no unbound quantity (`_bind_group`).** A text with quantity evidence (`_carries_quantity` on the raw and NFKC text, or a COUNT kind) that names the target must be a count of exactly the target's noun phrase (`trusted_count`); one that does not name the target refuses, except the closed measure phrase `<cardinal> <1-2 words> <tall|high|wide|long|deep|thick|old>`, which is how C02's `two stories tall` stays authorized. Conflicting totals refuse; with no quantity the total is one.
- **I4, positive owner binding (`_subject_owners`, `_leading_owner`).** An owner word is accepted only as the determiner directly before the target's noun phrase; any other owner word (`of hers`, `belongs to her`, `that is hers`, `hers`, `own`) refuses, and an apostrophe-s genitive fails I2. The owner states of the target, every bound count and every group requirement must be equal, where an article or bare noun states none. The model's target is never the only witness.
- **I5, source noun phrases (`_subject_owners`).** In every group requirement, each maximal run of open-class words that holds a word of the target must end with the target's whole noun phrase (`cup holder` and `cup handle` are not cups) and be followed by the end, a closed auxiliary or conjunction (`is`, `are`, `and`, `or`, `with`, ...) or a relation phrase. Anything else is an uncertified subject and refuses. A group requirement that names the target in no run refuses.
- **Pin in `validate_placement`.** The rebinding now also rejects a caller-built group whose `required_total`, relation or anchor differs from what the ledger binds. This closes a caller-forged-total hole the brief did not name; it only adds refusals.

**Removed (never widens authorization).** `_proven_distinct` and the two-letter prefix rule, `_same_object`, `_identity_agrees`, `_requirement_nominal` (fragment extraction), `_uncertain_unicode`, `_DEFAULT_IGNORABLE_RANGES`, `_ambiguous_targets`, and the cross-group geometry loop in `finalize_placements`. Each guarded a pair of groups or a spelling that I1, I2 or I5 now refuse earlier, and the finalize loop only compared two groups, which can no longer both be accepted. The Attempt 2 over-refusal of single-object plans (R-2, cat plus car) is gone with the prefix rule. Evidence that nothing widened: the differential probe below (0 violations in 3,774 random ledgers) and the tightened tests.

### Finding disposition

| Source finding | Class | Disposition | Tracked evidence |
|---|---|---|---|
| Opus A1 F1 (owner echoed by the model target) | identity / binding | I4 | `opus-a1-f1-*` rows (6) |
| Opus A1 F2 and Sol A1 F1 (invisible or combining characters in a NEGATIVE) | spelling / Unicode | I2 | `test_c2r_g2_every_negative_is_checked` (24), I2 property |
| Sol A1 F2, Opus A2 R-1 (`dice`/`die`, `cacti`, `exwives`, `dogs`/`animal`, `kine`/`cow`, `aices`/`aex`) | identity | I1 | `two-objects-*` rows (8 pairs), `test_c2r_g3_unresolved_identity_siblings` (12), I1 property |
| Opus A2 F1 (owner after the noun, or absent) | identity / binding | I4 | `opus-a2-f1-*` rows (6), I4 property |
| Opus A2 F2 (ASCII controls and DEL) | spelling / Unicode | I2 | `opus-a2-f2-*` rows (7), I2 property over the whole range |
| Sol A2 F1 (`two c?ps` and 32 siblings) | spelling / quantity | I2, I3 | `sol-a2-f1-*` rows (32), `test_c2r3_the_sol_sibling_sweep_has_32_distinct_cases` |
| Opus A2 R-2 (two-letter rule over-refuses single objects) | cost | removed with the rule | synthetic single-object corpus: 50 of 50 still place |
| Opus A2 MA (first occurrence only) | test gap | I4 owner set over every occurrence | `opus-a2-ma-second-occurrence` row |
| Opus A2 MB (unbound count unchecked) | test gap | I3 | `opus-a2-mb-unbound-count` row, `test_c2r_g3_unresolved_identity_siblings` single proposals |
| Opus A2 MC (finalize reverted) | test gap | I1 in `finalize_placements` | `test_finalize_never_accepts_a_second_decision_whatever_its_geometry`, `opus-a2-mc-red-cup-and-cup` |
| Sol A2 F2, Opus A2 N4 (manifest) | evidence | manifest frozen last, excludes the handoff and verification output | `verify_any.py` result below |
| Opus A2 N2 (property adequacy) | test | noun pools, characters and owner placement are drawn independently of the code; ASCII included | six new properties |

### Tracked tests changed or added (all expectations narrowing, none widening)

Rewritten or flipped because an invariant now refuses what an Attempt 1-2 test authorized:

- `test_later_objects_are_checked_against_every_earlier_accepted_one` became `test_finalize_never_accepts_a_second_decision_whatever_its_geometry` (cross-group geometry no longer exists).
- `test_grouping_records_why_no_placement_call_is_made`: `bench` plus `tiger` now `placement_target_ambiguous` for both.
- `test_a_count_of_another_noun_phrase_never_sets_the_total` and `test_outside_quantity_requires_exact_target_noun_phrase`: `two dogs` beside a cat or cup refuses (I3); a no-break space or full-width spelling refuses (I2).
- `test_review_quantity_detection_residuals_are_explicit`, `test_a7_numeric_classes_reconcile` (circled digit and superscript digit), `test_a7_negative_normalization_reconciles` (full-width group text): non-ASCII group texts refuse with `placement_count_unestablished` (I2). `trusted_count` itself still reads these numerals; its tracked rows are unchanged.
- `test_review_conflict_and_c02_c05_binding_probes_are_tracked`: `a two-story house` refuses (the hyphenated form is not the closed measure phrase); a row with the real C02 `two stories tall` text was added. The synthetic C02 edit row uses `a lakeside house`.
- `test_a8_distinct_objects_keep_their_own_groups` became `..._are_refused_as_a_pair_not_placed_separately`.
- `test_a9_one_identity_bearing_determiner_merges_or_refuses_like_a_bare_target` became `test_a9_an_owner_in_the_target_alone_never_authorizes` plus a same-owner-everywhere control that authorizes.
- `test_c2r_count_identity_determiner_reconcile`: a bare count beside an owned target refuses; `test_c2r_non_ascii_attribute_does_not_trigger_negative_guard` became `test_c2r_non_ascii_group_text_is_uncertain_not_a_negation_conflict`; `test_c2r_g1_trusted_owner_siblings` expects the full-width style to refuse; `test_c2r_g2_punctuation_symbols_spaces_stay_supported` became `..._review` with a `don't` / `don\u2019t` control that stays authorized.
- `test_repairs_share_the_request_extra_call_budget_across_objects` and `test_a_failed_repair_also_spends_the_shared_extra_call` became `test_two_objects_spend_no_placement_call_and_review` (a plan holds one group, so the shared budget is exercised by the single-object repair rows).
- Deleted, superseded: the Unicode properties with `min_codepoint=128` and the unlisted-plural property (replaced by the I2 and I1 properties), and the compound-symmetry property (its subject `_same_object` is removed; the compound pair rows remain and refuse through I1).

Added: `_REVIEW_REPRODUCTIONS` (one end-to-end row per reproduction, 63 rows, through all six stages by `_c2r_run`), C05 merge, control rows that must keep authorizing, the validate-pin row, the I5 rows and six properties (`test_c2r3_i1_...`, `i2_...`, two `i3_...`, `i4_...`, `i5_...`). The three Attempt 2 owner properties are kept. All property settings are exactly `@settings(max_examples=300, database=None, deadline=None, derandomize=True)`.

### Checks and exact commands (serial, one pytest process at a time)

Common environment: interpreter `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`, `PYTHONPATH=<worktree>\src;<worktree>\.tmp\c2r\a3-scratch`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TMP, TEMP, TMPDIR, `HYPOTHESIS_STORAGE_DIRECTORY` and `MYPY_CACHE_DIR` under `.tmp/c2r/a3-scratch/`; pytest with `-p no:cacheprovider -p origin_plugin -o pythonpath=<worktree>/src --rootdir=<worktree> --basetemp=<unique>`. The harness `a3_run.py` (copied to reports) asserts the import origin, so every log carries `ASSERTED_IMPORT_ORIGIN=`.

| Check | Command (via `a3_run.py`) | Result |
|---|---|---|
| ruff | `python -m ruff check src tests scripts --no-cache` | All checks passed |
| ruff format | `python -m ruff format --check src tests scripts --no-cache` | 388 files already formatted |
| flake8 | `python -m flake8 src tests` | clean |
| mypy | `python -m mypy` | Success: no issues found in 155 source files |
| Focused files, once, at the end | `python -m pytest tests/unit/test_missing_object_placement.py tests/unit/test_observation_audit.py -q` | 1138 passed in 21.47 s (A2: 1048) |
| Exploration, not tracked | the tracked properties and rows at `max_examples=3000, derandomize=False` on a copied tree (`a3_explore.py`) | 44 passed after two fixes (below) |

The exploration found two things before the final run. A real gap: an owner stated by the requirement alone beside a bare count and a bare target (`his cup is red`, `two cups`, `cup`) was authorized; I4 now requires equal owner states across the target, counts and group requirements, and the row `a3-explore-owned-requirement-bare-target` is tracked. And an over-claim in my own oracle: owners outside the count-lead grammar (`my`, `your`, `our`, `this`, `that`) review even when consistent, so the property makes no authorization claim for them.

### Property results

| Property (all 300 examples, derandomized, no database, no deadline) | Domain | Result |
|---|---|---|
| `test_c2r3_i1_random_multi_group_plans_never_authorize` | 2-4 proposals drawn from a 30-noun pool (review pairs included), five spellings, index-aligned texts; oracle counts distinct casefolded article-free spellings | passes; distinct >= 2 gives no group and only `placement_target_ambiguous`; one spelling merges to one group |
| `test_c2r3_i2_any_character_outside_the_closed_alphabet_never_authorizes` | one code point of the whole range 0-0x10FFFF, ASCII included, at any position of four templates (NEGATIVE, group, quantity, measure); oracle is plain ASCII letter, digit, space | passes |
| `test_c2r3_i3_an_unbound_quantity_never_authorizes` | 18 quantity phrases, 7 kinds, before or after the group, two phrasings, disjoint noun pools | passes |
| `test_c2r3_i3_a_numeral_anywhere_in_an_outside_text_never_authorizes` | numeral in an outside text with suffixes | passes |
| `test_c2r3_i4_owner_placement_property` | owner (or none, or an article) at random in target, count and requirement; six post-nominal owner forms; oracle written by hand | passes |
| `test_c2r3_i5_a_fragment_of_the_source_noun_never_authorizes` | six extra nouns after the target (refuse) against five pre-modifiers (authorize) | passes |
| kept: `test_c2r_g1_identity_triples_property`, `..._every_grouped_requirement_property`, `..._genitive_property` | Attempt 2 | pass |

### Differential probe (untracked)

`a3_probe.py` runs 4,000 seeded random ledgers (entities, counts, owners, relations, negatives, 15 percent weird code points, 1-2 proposals) through the six-stage run on the candidate and on a copied tree whose `observation_audit.py` is `git show 1011380:...` (blob `3e13f246...`, sha256 `88f20147...`, checked byte for byte against `git rev-parse`). Result (`a3-differential.txt`): 3,774 evaluated rows, base authorized 1,197, candidate authorized 490, **0 rows where the candidate authorizes and the base did not or with another total**. 176 candidate and 210 base rows raised a harness `ValidationError`, `StopIteration` or `ObservationAuditError` in the six-stage helper (ledger boundary or forged-group reply); none counts as an authorization.

### Over-refusal cost (`a3-overrefusal-summary.txt`, planning level)

- **C01-C14 requirement texts, 20 single-object probes** (target chosen by hand, one per case and kind): base forms a group in 11, the candidate in 6; 5 are lost, 0 gained. Lost: C01 `A uniformed person wearing a peaked cap remains present.` (I5, `person wearing ...` is not the noun `person`), C10 twice (`far-left light-gray shirt`, hyphens fail I2) and C11 twice (`The selected person's shirt...`, an apostrophe genitive fails I2/I4). C02 `balcony` and C05 `children` are retained.
- **50 synthetic single-object plans** (10 COCO-style nouns including cat/car, bear/bed, bowl/book; five shapes): 50 of 50 still form their group with the same totals; the Attempt 2 two-letter rule over-refusal is removed.
- Accepted costs: hyphenated measures (`two-story`), hyphenated or apostrophe texts, a post-nominal `wearing` clause, and any outside quantity of another noun (`two chairs` beside a cup) now go to review.

### Copied-tree mutants (focused tests only, import origin asserted, `a3_mutants.py`, `a3-mutants.json`)

Seven mutants, one per changed invariant line, each run on a copy with only its focused selection and restored byte for byte afterwards. M4 was rerun on the final bytes after the I4 tightening; its line is the only one that changed, and M1-M3, M5-M7 ran on the pre-tightening bytes with unchanged target lines.

| Mutant | Changed line | Kill |
|---|---|---|
| M1 | I1 gate `len(by_target) > 1` becomes `> 2` | killed, 25 failed |
| M2 | I2 drops the raw-text pass (the NFKC pass alone) | killed, 24 failed. The NFKC pass is redundant defense in depth: an ASCII string equals its NFKC form, so only the raw pass can fail first. |
| M3 | I3 outside unbound quantity ignored | killed, 11 failed |
| M4 | I4 owner-equality check disabled | killed, 26 failed (rerun on final bytes) |
| M5 | I5 drops the whole-noun-phrase tail check | killed, 1 failed (the I5 property; the `i5_rows` test was added after this run and is not rerun, `not_run`: it kills M5 by the same path, reasoned, not measured) |
| M6 | finalize gate `len(decisions) > 1` becomes `> 2` (the MC analogue) | killed, 10 failed |
| M7 | validate pin of `required_total` disabled | killed, 1 failed |

The Attempt 2 mutants M1-M3 and the Opus mutants MA, MB and MC target Attempt 2 code that no longer exists. Their invariants are covered by the retained rows `test_c2r_g2_every_negative_is_checked`, `test_c2r_g1_casefold_count_authority` and the MA, MB and MC rows listed in the finding table; they were not replayed (`not_run`, target removed).

### Configuration audit

No operational setting, schema, example or profile changed (**Configuration impact None**). One side effect is a PM decision, not a change: with I1 the effective capacity is one group, so `placement_planning.max_placements_per_audit` above 1 (the example profiles declare 2; dev declares 1) has no effect on authorization; the schema and its bounds tests are untouched.

| Value or behavior changed | Configuration path | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Single ADD group, `len(by_target) > 1` | None; authorization invariant | `placement_groups` after the `max_placements_per_audit` check | None | I1 property, `two-objects-*` rows, mutant M1 | safety-bound |
| Closed alphabet `_CLOSED_WORD`, `_CLOSED_TEXT`, `_APOSTROPHE`, final period | None; authorization invariant | `_closed_alphabet` on raw and NFKC text | None | I2 property over 0-0x10FFFF, A2 F2 rows, mutant M2 | safety-bound |
| Contraction allowance (apostrophe-free form is a closed function word) | None; grammar | `_closed_alphabet(contractions=True)` for NEGATIVE only | None | `don't` / `don\u2019t` control row | protocol-bound |
| `_ARTICLES`, `_IDENTITY_DETERMINERS` | None; existing determiner grammar | `_target_identity`, `_leading_owner`, `trusted_count` | None | C05 merge, owner rows | protocol-bound |
| `_OWNER_WORDS` (`hers`, `theirs`, `mine`, `yours`, `ours`, `thy`, `thine`, `whose`, `own`, plus determiners) | None; authorization invariant | `_subject_owners` | None | I4 property, A2 F1 rows | safety-bound |
| `_POST_NOMINAL_WORDS` (closed auxiliaries, `and`, `or`, `with`) | None; authorization invariant | `_subject_owners` | None | I5 property and rows, mutant M5 | safety-bound |
| `_MEASURE_ADJECTIVES` and the 2-3 word measure shape | None; grammar | `_is_measure_phrase` | None | C02 real-text rows; `two-story` and outside-quantity refusals, mutant M3 | protocol-bound |
| Owner-state equality across target, counts and group requirements | None; authorization invariant | `_bind_group` | None | I4 property, exploration row, mutant M4 | safety-bound |
| `validate_placement` pin of `required_total`, relation and anchor | None; authorization invariant | `_bind_group` result compared with the group | None | `test_c2r3_validate_placement_pins_the_group_to_the_trusted_text`, mutant M7 | safety-bound |
| `finalize_placements` refuses every accepted decision beyond one | None; authorization invariant | decision count | None | finalize row, `mc-red-cup` row, mutant M6 | safety-bound |
| Retained and unchanged: `_COUNT_LEADS`, `_COUNT_TAILS`, `_COUNT_LOCATION`, `_NUMBER_WORDS`, `_QUANTITY_WORDS`, `_IRREGULAR_PLURALS`, `_IRREGULAR_COMPOUND_MIN_PREFIX`, nominal grammar | None; Attempt 1-2 grammar | existing parsers | None | existing rows | protocol-bound |
| Test pools, quantity phrases, owner lists, Hypothesis settings, synthetic boxes | Test-only | Hypothesis, labelled doubles | Test-only | six new and three kept properties | test-only |

No unclassified literal, configurable or artifact-bound addition, ignored setting, hidden material default or defect is retained in the changed path.

### Self-review (CLAUDE.md section 13 checklist on my own diff)

- **Correctness and edge paths.** Every acceptance criterion and invariant has a tracked row and a property or mutant; C02 and C05 authorize end to end; ordinary single-object plans authorize; Decision 126 code was not touched; T3 `trusted_count` rows, T5 rows and the retained M1/M3 rows pass. The exploration found and I fixed one real owner gap.
- **Security and secrets.** No `.secrets` access, network, providers, GPU or installs.
- **Evidence binding and lifecycle.** The manifest is frozen last and verified; no process was left running; no service started.
- **Configuration.** None, audited above.
- **Docs.** Intermediate attempt: central docs unchanged on purpose (see handoff).

### Residuals and risks for the PM

- **R-a, same class as base, fail-open by nature:** a NEGATIVE or an outside, non-quantified requirement that names the added object with an unrelated spelling (hypernym or synonym such as `no animals` for a dog, or `the animal is brown` for dogs) is not seen. The differential shows no new authorization against base; the model's `visible_count` is the only guard. Not closable by spelling.
- **R-b:** the quantity vocabulary (`_QUANTITY_WORDS`, numerals) is a finite list; an unlisted quantifier such as `a bunch of` is not detected as quantity evidence. The property covers the listed and 18 extra phrases.
- **R-c:** `max_placements_per_audit` above 1 is now moot (see Configuration audit); the PM decides whether to lower the example profiles or the schema floor.
- **R-d:** `docs/architecture.md:42`, `tasks/IMPLEMENTATION_PLAN.md`, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md` and the note index are not updated (docs once, at acceptance).
- **PM confirmation requested:** the measure-phrase carve-out of I3 (`<cardinal> <words> <tall|high|wide|long|deep|thick|old>`) is my addition so that C02's real count text stays authorized as the brief requires.

### not_run and cleanup

**not_run:** full suite and CI (PM-owned); Linux, GPU, cloud, live Qwen/SAM/editor/Gemini/provider runs, quality and performance (out of scope or prohibited); installs, commit and push (prohibited); replay of Attempt 2 mutants M1-M6 and Opus MA/MB/MC (target code removed); a rerun of mutant M5 against the `i5_rows` test (added afterwards); fresh independent reviews (PM-owned); central docs (acceptance task).

**Cleanup.** The scratch tree `.tmp/c2r/a3-scratch/` (base copy, mutant copy, basetemps, fixtures, hypothesis, mypy and tmp directories, probe data) held 864 files and 197,631,967 bytes (about 188.5 MiB), measured before deletion. It contained no link or junction (asserted by the copy scripts). It is deleted with `Remove-Item -Recurse` after copying the small harness scripts, the over-refusal JSON, the differential summary and the logs into `.tmp/c2r/reports/`; `a3-cleanup.json` records the inventory and the post-deletion check. Nothing else outside that tree was created: no bytecode, no pytest or ruff cache, no OS-temp use.

### Lessons learned

- A spelling comparison between two phrases can never prove they name different objects; an invariant over the plan (one group) removes the need for any such proof. Prefer a plan-level allowlist to a pair-level distinctness rule.
- A property oracle written from the same mental model as the code shares its blind spot; the 3000-example non-derandomized exploration, not the 300-example tracked run, found the owner asymmetry. Run the explore pass before freezing.
- Over-refusal belongs in the report: measure it on real requirement texts and on a synthetic single-object corpus, against the base.
- Decision 130 property domains must start at code point 0 and include ASCII; a tracked strategy that starts at 128 hides every ASCII control.

### Handoff

- **Current status:** REVIEWING. Attempt 3 (Sonnet 5.5, tier 2, Sonnet attempt 1 of 2) implements I1-I5. Static checks clean; focused files 1138 passed; seven targeted mutants killed; differential 0 violations in 3,774 ledgers; over-refusal reported. Branch `c2r-20261003`, base `1011380`, nothing committed or pushed.
- **What was already done:** the redesign in `src/image_correction/observation_audit.py`; the tracked row table, six properties and the rewritten expectations in `tests/unit/test_missing_object_placement.py`; the harness, probes and logs under `.tmp/c2r/reports/` (scripts `a3_*.py`); scratch deleted; manifest frozen last.
- **What the next agent must do:** verify the manifest first (`python .tmp/pm-scripts/verify_any.py <worktree> .tmp/c2r/reports/candidate-manifest.json`, expect `bad 0`); review only the delta against the finding table and the changed lines; hunt with the tracked properties at larger `max_examples` on a copied tree; the PM decides the R-a to R-d residuals, confirms the measure-phrase carve-out and `max_placements_per_audit`, and updates the central docs once at acceptance.
- **What must not be repeated:** Attempt 1-2 per-instance denylists; the full suite in a worktree; replaying removed Attempt 2 mutants; re-running the differential or exploration on unchanged bytes; any `.secrets` access, provider call, install, commit or push.

## Attempt 4 (tier 2, Sonnet 2 of 2, round-2 fix of the A3 review classes)

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name:** R2 C2R Attempt 4, close the H1-H5 classes of the two failed Attempt 3 reviews.
- **Responsible role:** Implementer; Sonnet 5.5 (`claude-sonnet-5-5`), agent definition `sonnet-implementer-high`, tier 2, Sonnet attempt 2 of 2 (the last tier-2 attempt). Skills `config-audit`, `handoff-report`. Effort high because the change decides edit authorization.
- **Objective:** H1 (P2): every group-bound and every quantity-bearing requirement parses as a whole under a closed sentence grammar. H2 (P2, PM decision pending user review): autonomous placement is one object, enforced by the schema. H3 (P3): closed measure frame. H4 (P3): the closed alphabet covers every ledger text before any classification. H5 (P3): tracked rows for the owner shapes. Sol F4 is not a code change.
- **Scope and affected files:** `src/image_correction/observation_audit.py`, `src/image_correction/config.py`, `configs/external-qwen.example.yaml`, `configs/services/correction.example.yaml`, `tests/unit/test_missing_object_placement.py`, this record. `configs/dev.yaml` is untouched (it already says 1).
- **Constraints:** worktree only, canonical read-only venv, scratch `.tmp/c2r/a4-scratch/`, no `.secrets`, network, GPU, provider, install, commit or push; one serial pytest process at a time; central docs untouched on purpose (docs once, at acceptance).
- **What must not be repeated:** per-instance denylists, pair-level distinctness proofs, a fragment-extraction subject, the full suite in a worktree, rebinding of example-profile hashes (none found).

#### Configuration impact (replaces the stale "None" of the brief above for Attempt 4)

| Setting | Schema and source | Change | Profiles and examples |
|---|---|---|---|
| `placement_planning.max_placements_per_audit` | `PlacementPlanningSettings`, `src/image_correction/config.py` | bound `Field(ge=1, le=8)` becomes `Field(ge=1, le=1)`; any value above 1 fails at load with a pydantic "less than or equal to 1" error naming the field | `configs/external-qwen.example.yaml` 2 -> 1, `configs/services/correction.example.yaml` 2 -> 1 (plus the timeout comment: one object, 120 s of the 240 s planning stage), `configs/dev.yaml` already 1. No `production` or `h200` profile declares the key. |
| deadline validator in `RuntimeSettings` | same file | formula unchanged (`count x (1 + max_schema_repairs) x request_timeout`); the count is now always 1. Only the comment changed. | Worst case with the example is 120 s (1 x 2 x 60); at the widest vision timeout (120 s per call, one repair) it is exactly the 240 s stage. |

**Bound reports and evidence hashes.** I searched tracked files and `runs/` for the sha256 of the two example profiles and for `max_placements_per_audit` under `runs/`: no tracked document, report, manifest or evidence bundle binds either example file's hash (the only `runs/` hit is an irrelevant pytest log). Nothing is rebound or re-hashed. Before the edit: external-qwen `e57e82bf...`, correction `66a16d68...`, dev `da068570...`. The PM should still confirm against any ledger that is not in the tree.

### Design (the fail-closed invariant)

The unit of trust is the sentence, not a fragment of it. `_certify_subject` returns a subject only when the whole requirement parses under this closed grammar; anything else returns None and the plan reviews with `placement_count_unestablished`.

```
sentence  := [there is | there are] NP [COPULA ADJECTIVE | [COPULA] RELATION anchor-NP]
           | NP (has | have) NP
NP        := [article | owner determiner] 1-5 open-class words
COPULA    := is | are | was | were      (_COPULAS; the has frame uses _HAS_VERBS := has | have)
```

- The RELATION frame is open to RELATION requirements only. The target must be the whole head of the one NP that names it (`_is_head`), and its word forms must occur exactly once in the text, as the tail of that NP (`_names_only_here`). Owners are determiners only: every owner word is in `_NOMINAL_FUNCTION_WORDS`, so it is never open-class and `the cup is hers`, `a cup with her name`, `a red cup and mine` have no parse.
- Every other shape refuses by construction: any `<word> of <NP>` (the first NP fails to end the sentence), a second NP (`a cup and a cup`, `a saucer with a cup`), `and`/`or`, passives and relative clauses (`is owned by Alice`), and predicates of more than one token.
- **Grouping.** Requirements merge only when their certified source NPs are equal (modifiers included, article dropped, NFKC and casefold, plural-tolerant per word). `a red cup` plus `a blue cup`, both proposed as `cup`, give `placement_target_ambiguous`. A text that names the target twice refuses.
- **Quantities.** A quantified text that names the target must be a `trusted_count` whose counted phrase equals the target's nominal (corrected in Attempt 5, Opus A4 N2: only a count inside the group also joins the group's noun-phrase comparison, so an outside SATISFIED `two cups` beside a group `a red cup` with target `cup` binds total 2); a quantified text that names another thing must be the closed measure frame `<NP> <copula> <cardinal> <unit> <dimension>` over `_MEASURE_UNITS` and `_MEASURE_ADJECTIVES` (H3). C02's real text `The lakeside house remains two stories tall.` stays authorized.
- **H4.** After the group texts and the negation check, `_closed_alphabet` is applied to EVERY ledger text (contractions only in NEGATIVE texts) before any text is classified. An outside text with a stray character can no longer hide a quantity or a noun.
- **H2.** `MAX_AUTONOMOUS_PLACEMENT_GROUPS = 1` (safety-bound I1) is the gate in `placement_groups`, and the schema accepts only 1. `MAX_PLACEMENT_GROUPS = 8` remains the wire ceiling of `PlacementLimits`.
- **Relation precedence.** `_bound_relation` runs before the sentence parse for RELATION requirements, so relation codes (`placement_relation_unestablished`) keep precedence over the count code.

### Invariant to fix table

| Class | Review source | Invariant | Fix | Tracked evidence |
|---|---|---|---|---|
| H1 whole-sentence parse | A3 reviews (Opus and Sol), PM triage H1 | closed sentence grammar, equal NPs, head and single-mention rules | `_certify_subject`, `_certified_phrase`, `_is_head`, `_names_only_here`, `_closed_predicate`; `_bind_group` rewritten | 126 `h1-*` rows through all six stages, two-NP rows, `_certify_subject` table, properties P1-P3 |
| H2 single object | PM triage H2 (decision pending user review) | schema bound 1 | `le=1`, both examples, constant `MAX_AUTONOMOUS_PLACEMENT_GROUPS` | `test_c2r4_h2_*` (values 2, 3, 8, both examples, 0, 1), invalid-settings row, worst-case test, mutants M7, M8 |
| H3 measure carve-out | PM triage H3 (P3) | closed units, certified subject, whole parse | `_is_measure_phrase` rewritten | 34 `h3-*` rows, C02 positive rows (6 unit forms), property P4, mutant M4 |
| H4 every ledger text | PM triage H4 (P3) | I2 before classification | loop over `ledger.requirements` | 8 `h4-*` rows, property P5, mutant M5 |
| H5 owner rows | PM triage H5 (P3) | owners are determiners only | rows | 7 `h5-*` rows incl. `two cups` + each of `the cup is hers`, `a red cup and mine`, `a cup with her name`, `the cup is owned by Alice`; mutants M1, M9 |
| Sol F4 | PM triage note | not a code change | recorded as a PM decision, below | none |

### Tracked tests changed or added

Narrowing only. Changed: `("a cup and a saucer", "entity", None)` in `test_review_quantity_detection_residuals_are_explicit` (two NPs now refuse); `test_placement_worst_case_must_fit_the_planning_stage_deadline` rewritten for one object (default 1 x 2 x 60 = 120 s, widest 120 s inside exactly 240 s, planning 239 s fails, no repairs passes at 239 s); the `("max_placements_per_audit", 3)` override row removed; the invalid-settings row `({"max_placements_per_audit": 2}, "less than or equal to 1")` added; `test_configuration_bounds_match_the_protocol_limits` compares the schema to `MAX_AUTONOMOUS_PLACEMENT_GROUPS` (read through the module so the base commit still imports); the harness helper `_c2r_run` now supplies three disjoint boxes for a three-object group (`_c2r_boxes`), which C05 needs.

Added: `_H_ROWS` (175 end-to-end refusal rows: h1 126, h3 34, h4 8, h5 7) with `test_c2r4_every_review_reproduction_refuses_end_to_end` and a coverage test that names every review reproduction text; two-source-NP rows; four authorized bases (`a cup`, attribute plus `two cups` total 2, C02, C05 total 3) and 13 positive controls that must keep authorizing (the over-refusal guard); the owner-word-outside-open-class test; the `_certify_subject` table; two H2 config tests; five properties.

### Property results (all `max_examples=300, database=None, deadline=None, derandomize=True`)

| Property | Domain (drawn independently of the grammar) | Result |
|---|---|---|
| P1 word insertion | one random open-class word (a plain pool or any 1-8 letter word) at any token position of any item of the four authorized bases; oracle: total unchanged or refusal | passes |
| P2 `X of` insertion | a random head word plus `of` at any position of any requirement the edit rests on, four bases including C02 and C05; oracle: refusal | passes |
| P3 grouping equality | two requirements, each with no or one of the colours, five target spellings; oracle: merges to total 1 exactly when the colours are equal, else `placement_target_ambiguous` | passes |
| P4 measure exemption | leads (including `A queue` and `The number of dice`), four copulas, cardinals, 6 dimension adjectives, a noun from an outsider pool or random letters; oracle: exemption only for a listed unit under the `The house` lead | passes |
| P5 closed alphabet over outside texts | any code point 0-0x10FFFF, ASCII included, at any position of three outside texts; oracle plain ASCII; positive control with the clean text | passes |
| kept from A3: I1-I5 properties and the A2 owner properties | unchanged | pass |

Exploration, untracked (`a4_explore.py`): every `c2r` test at `max_examples=3000, derandomize=False` on a copied tree: **419 passed in 202 s**, no finding. (The exploration of A3 found one real gap; this one found none, and the two harness and mutant gaps below were found by other means.)

### Checks and exact commands (serial, via `.tmp/c2r/reports/a4_run.py`, interpreter `.venv\Scripts\python.exe`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TMP/TEMP/caches under the scratch)

| Check | Command | Result |
|---|---|---|
| ruff | `python -m ruff check src tests scripts --no-cache` | All checks passed |
| ruff format | `python -m ruff format --check src tests scripts --no-cache` | 388 files already formatted |
| flake8 | `python -m flake8 src tests` | clean |
| mypy | `python -m mypy` | Success: no issues found in 155 source files |
| Focused files, once, at the end | `python -m pytest tests/unit/test_missing_object_placement.py tests/unit/test_observation_audit.py -q` (origin plugin asserts `ASSERTED_IMPORT_ORIGIN`) | **1374 passed** in 30.5 s (A3: 1138) |

Preparation failures, not hidden: after the grammar patch four tests failed (RELATION requirements expected their relation code, so `_bound_relation` now runs first; singular and plural NP equality needed `_same_word`; one row was flipped as listed); my first test append tripped my own guard; the worst-case test first used a planning stage below the planner deadline (180 s), so boundaries are tested at 239 s; the C05 base failed because the harness handed two boxes to a three-object group (fixed in the helper, not in the product); ruff then reported RUF001 on four homoglyph fixtures (now `\u` escapes), SIM905 and RUF005.

### Copied-tree mutants (focused tests only, origin asserted, `a4_mutants.py`, `a4-mutants.json`, restored byte for byte)

| Mutant | Changed line | Kill |
|---|---|---|
| M1 (MX1) | `_closed_predicate`: drop `_open_class(rest, 1)` on the adjective | killed, 4 failed (the `h5` rows) |
| M2 | `_names_only_here` returns True | killed, 4 failed |
| M3 | `_is_head` `and` becomes `or` | **survived first** (`_names_only_here` shadowed it for a single-word target; a reordered multi-word head such as `a cup red` for `red cup` was not tracked). Added rows `a cup red`, `a glass wine`, `a cup handle`; rerun: killed, 2 failed |
| M4 | `_is_measure_phrase` unit check removed | killed, 1 failed |
| M5 | H4 loop `ledger.requirements` becomes `requirements` | killed, 15 failed |
| M6 | NP phrase equality across the group disabled | killed, 9 failed |
| M7 | schema `le=1` becomes `le=8` | killed, 8 failed |
| M8 | I1 gate `> MAX_AUTONOMOUS_PLACEMENT_GROUPS` becomes `> 2` | killed, 15 failed |
| M9 | owner determiner dropped (`owner = None`) | killed, 12 failed |

M1, M2 and M4-M9 ran on the tests before the three reorder rows and the lint-only `\u` escapes were added; the runtime bytes were identical for every run (the later test edits only add refusal rows), so those results stand and are not replayed.

Not replayed (`not_run`, target removed or unchanged): the A3 mutants M1-M7 whose lines did not change (`_closed_alphabet`, finalize gate, validate pin, owner-agreement line), and all A2 mutants.

### Differential probe vs `1011380` (fresh, untracked; `a4_diff.py`, `a4-differential.txt`)

4,000 seeded ledgers (seed 20261004; shapes widened to the A4 grammar: existence and has frames, modifiers, `X of`, `and`, owner tails, event phrases, measure text, 15 percent stray characters) run through all six stages on the candidate tree and on a copied tree whose `observation_audit.py` is `git show 1011380:...` (blob hash verified against `git rev-parse`), with `prompts/` and `configs/` copied into both. Result: 3,894 evaluated, base authorized 1,574, candidate authorized 360, **0 rows where the candidate authorizes and the base did not or with a different total**. 1,214 base-authorized rows are refused by the candidate: the probe mix is deliberately adversarial, so this is not the production over-refusal rate (below). Harness errors (ledger boundary, forged-group reply): base 149, candidate 131, none counted as authorization.

### Over-refusal cost (`a4_over.py`, `a4-overrefusal-summary.txt`, planning level, candidate vs base)

- **C01-C14, 20 single-object probes** (hand-picked targets): base forms a group in 11, candidate in 4; **7 lost, 0 gained, no total changed.** A3 lost 5 of these; the two new losses are C04 `The children are playing together rather than posing.` (a multi-token predicate, and that case does not add children anyway) and C07 `A person and umbrella are present.` (a second NP behind `and`, refused by the grammar). The other five are the A3 losses (C01 `person wearing ...`, C10 x2 hyphen, C11 x2 apostrophe). C02 `balcony` and C04/C05 `children` (total 3) are retained.
- **H4 cost on the fixtures:** 11 of the case requirement texts (hyphens, commas, apostrophes, for example `eight-ray`, `lakeside house, mountains and lake`) fall outside the closed alphabet, so any placement plan in a ledger that holds such a text now reviews, whichever requirement the target names. The C01 and C08 attribute, C09, C10 count and C12-C14 probes were already refused on base for other reasons.
- **Synthetic single-object plans:** 130 plans (10 nouns x 13 shapes): base 130 group, candidate 110, **20 lost, 0 gained.** All 20 are two shapes: a multi-token event phrase (`a cat sleeping on the bench`) and a two-token predicate (`the cat is very red`). Entity, modified entity (`a red cat`), `there is a cat`, `the room has a cat`, relation, count, colour plus negative, global, one-token event and two-count-form shapes all keep their group with the same totals.
- **Accepted cost:** the grammar's one-token predicate and one-NP limits. Wider predicates need a lexicon and are not closed by spelling.

### Configuration audit

| Value or behavior changed | Configuration path | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Autonomous placement capacity | `placement_planning.max_placements_per_audit` | `Field(ge=1, le=1)`, pydantic message names the field | `external-qwen.example.yaml` 1, `services/correction.example.yaml` 1, `dev.yaml` 1 | `test_c2r4_h2_placement_capacity_is_pinned_to_one_object` (2, 3, 8, 0 fail; 1 passes and reaches `PlacementLimits`), invalid-settings row, `..._every_tracked_profile_declares_one_placement_object`, mutant M7 | schema bound: safety-bound (I1), documented in `config.py` |
| `MAX_AUTONOMOUS_PLACEMENT_GROUPS = 1` | None; authorization invariant | `placement_groups` gate, bounds test against the schema | None | I1 property, `two-objects-*` rows, mutant M8 | safety-bound |
| `MAX_PLACEMENT_GROUPS = 8`, `MAX_ADDED_INSTANCES = 8` | `PlacementLimits` wire ceiling (second also the schema bound of `max_added_instances`) | `PlacementLimits.__post_init__` | profiles keep `max_added_instances: 2` | bounds test | protocol-bound |
| Deadline validator (count 1) | `placement_planning.*` with `correction.*` timeouts | `RuntimeSettings` validator | both services examples | `test_placement_worst_case_must_fit_the_planning_stage_deadline` | configurable (unchanged formula) |
| `_EXISTENCE_LEADS`, `_COPULAS`, `_HAS_VERBS` | None; sentence grammar | `_certify_subject` | None | `_certify_subject` table, positive controls | protocol-bound |
| NP bound `_NOMINAL_MAX_WORDS` (1-5), open-class test | None; sentence grammar | `_certified_phrase` | None | `a b c d e cup` (5) and `a b c d e f cup` (6) rows | protocol-bound |
| `_MEASURE_COPULAS`, `_MEASURE_UNITS`, `_MEASURE_ADJECTIVES` | None; closed measure frame | `_is_measure_phrase` | None | C02 and five other unit rows, property P4, mutant M4 | protocol-bound |
| Closed alphabet applied to every ledger text | None; authorization invariant | `_bind_group` | None | 8 `h4-*` rows, property P5, mutant M5 | safety-bound |
| Owner agreement `len({...}) > 1` | None; authorization invariant | `_bind_group` | None | owner rows, mutant M9 | safety-bound |
| Test pools, rows, `_H_ROWS`, `_c2r_boxes`, Hypothesis settings | test-only | labelled doubles | test-only | all of the above | test-only |

No unclassified literal, undocumented material default, ignored field or defect is retained in the changed path. No new user-controlled value was introduced; the only configuration change narrows an accepted range.

### Self-review (CLAUDE.md section 13 on my own diff)

- **Correctness and edge paths.** Each review reproduction (`a stack of cups`, `a row of chairs`, `lots of cups`, `a trio of cups`, `a drawing of a cup`, `the handle of the cup is blue`, `the cup is owned by Alice`, `a cup and a cup`, red plus blue) refuses end to end; C02 and C05 and the single-object controls authorize. The diff only narrows authorization (differential 0 violations).
- **Security and secrets.** No `.secrets` access, network, provider, GPU or install.
- **Evidence binding and lifecycle.** No process left, no service started; manifest frozen last.
- **Configuration.** Audited above; example profiles changed with the schema; no bound hash found.
- **Tests and docs.** 1374 focused tests pass; 9 mutants killed; docs untouched (acceptance task).
- **Hardest cases I checked.** The `_is_head` mutant survived until multi-word reordering rows were added: a single-word target hides redundancy between two checks, so the multi-word target rows are tracked.

### Residuals and PM decisions pending user review

- **H2 (PM decision pending user review).** Autonomous placement is single-object. Two or more objects go to review. This follows from I1 (no lexicon-free pairwise proof) and narrows `approved_scope`, whose multi-object autonomy is gone.
- **Sol F4.** An empty REVIEW fallback is identical on base for `review_required`. For `approved_scope`, the loss of multi-object autonomy is the H2 decision.
- **N2 (Opus, pre-existing).** A plural subject without a count binds total 1 (`cups are red` with no count requirement). Unchanged from base; the model's `visible_count` and the box geometry are the only further guards.
- **R-a (unchanged, fail-open by nature).** A hypernym or synonym with an unrelated spelling in a NEGATIVE or an outside text is not seen.
- **R-b.** The quantity vocabulary is a finite list; adjectives such as `plentiful` imply multiplicity and are not detected.
- **Design choices to confirm.** NP-to-target uses head matching, so modifiers are allowed with a single requirement, while NP-to-NP equality across the group is required. The RELATION predicate frame is open to RELATION requirements only. H4 makes every ledger text strict, so commas, hyphens and apostrophes in an unrelated text now review a placement (11 of the C01-C14 requirement texts hold one). Multi-token event and attribute predicates (`a cat sleeping on the bench`) review.
- **Central docs not updated (docs once, at acceptance):** `docs/architecture.md:39`, `prompts/README.md:27` (both say one call per object, still true; add the single-object note), `tasks/IMPLEMENTATION_PLAN.md`, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md` and the note index.

### not_run and cleanup

**not_run:** full suite and CI (PM-owned); Linux, GPU, cloud, live Qwen/SAM/editor/Gemini runs, quality and performance (out of scope or prohibited); installs, commit and push (prohibited); fresh independent review (PM-owned); the A2 and unchanged A3 mutants (target removed or line unchanged); central docs.

**Cleanup.** The scratch tree `.tmp/c2r/a4-scratch/` (diff-base and diff-cand trees, mutant copy, basetemps, fixtures, hypothesis, mypy and tmp directories, probe data) held 1,561 files and 214,481,700 bytes (about 204.5 MiB), measured before deletion with no link or junction. It is deleted after the small harness scripts, the over-refusal JSON, the differential summary and the logs were kept in `.tmp/c2r/reports/`; `a4-cleanup.json` records the inventory and the post-deletion check. The A3 manifest is preserved as `a3-candidate-manifest.json`.

### Lessons learned

- A sentence grammar must close the whole sentence. Authorizing "the last words of a run" lets every `X of` frame, second noun phrase and owner tail through; require equality of the whole parse instead.
- When two checks overlap (`_is_head` and `_names_only_here`), a mutant on the redundant one survives until a case separates them; write the separating row (reordered multi-word target) when the invariant is stated.
- A test helper with a fixed fixture size (two boxes) can mimic a product failure for a larger valid case (three children). Read the helper before changing product code.
- Narrowing a schema bound means changing every example profile in the same change set and checking for evidence hashes that bind them.

### Handoff

- **Current status:** REVIEWING. Attempt 4 (Sonnet 5.5, tier 2, Sonnet attempt 2 of 2) closes H1-H5. Static checks clean; focused files 1374 passed; nine targeted mutants killed (one first survivor fixed by new rows); differential 0 violations in 3,894 ledgers; 3,000-example exploration 419 passed; over-refusal reported. Branch `c2r-20261003`, base `1011380`, nothing committed or pushed.
- **What was already done:** the closed-grammar redesign in `src/image_correction/observation_audit.py`; the schema pin in `src/image_correction/config.py` and both example profiles; the tracked tables, properties and rewritten expectations; harness, probes and logs under `.tmp/c2r/reports/` (scripts `a4_*.py`); scratch deleted; manifest frozen last.
- **What the next agent must do:** verify the manifest first (`python .tmp/pm-scripts/verify_any.py <worktree> .tmp/c2r/reports/candidate-manifest.json`, expect `bad 0`); review only the delta against the invariant table and the changed lines; confirm the H2 decision and the design choices; update the central docs once at acceptance.
- **What must not be repeated:** per-instance denylists; the full suite in a worktree; replaying unchanged mutants; rerunning the differential, exploration or over-refusal probe on unchanged bytes; any `.secrets` access, provider call, install, commit or push.

## Attempt 5 (tier 3, Opus 1)

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name:** R2 C2R Attempt 5, close H1 grouping by the whole parsed sentence (Opus A4 review F1, P2).
- **Responsible role:** Implementer; Opus 5.5 (`claude-opus-5-5`), agent definition `opus-implementer-high`, tier 3, attempt 1 of 4 (tier 2 exhausted; decision 132 caps escalation at Astra). Host Claude Code. Skills `config-audit`, `handoff-report`. Effort high: the fix is narrow but decides authorization.
- **Objective:** requirements merge into one group only when their whole certified parses agree in every identity-bearing slot; record N1 as a named residual; correct the N2 sentence; tracked rows and a parser-independent merge property. Source of truth: `.tmp/c2r/prompt-a5.md`.
- **Current status at start:** REVIEWING after A4 (Opus FAIL on F1, Sol READY); uncommitted A1-A4 delta on base `1011380`.
- **Scope and affected files:** `src/image_correction/observation_audit.py`, `tests/unit/test_missing_object_placement.py`, this record. No configuration, schema or profile file changes.
- **Constraints:** worktree only; canonical read-only venv with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`; TMP, TEMP, TMPDIR, `HYPOTHESIS_STORAGE_DIRECTORY` and `MYPY_CACHE_DIR` under `.tmp/c2r/a5-scratch/`; pytest with `-p no:cacheprovider`, unique `--basetemp`, no `-n`, one process at a time; no `.secrets`, GPU, network, provider, install, commit or push.
- **What must not be repeated:** per-instance denylists; pair-level distinctness proofs; widening any acceptance rule; the full suite in a worktree.

#### Configuration impact

**None.** The change is a comparison between already-certified parses inside `_bind_group`; no setting, schema, example or profile changes, and no new user-controlled value. The new literals are frame names and the count-location relation `"on"` (protocol-bound grammar constants) and the merge rule itself (safety-bound). Production and h200 keep `review_required`, so autonomous placement stays a dev (`approved_scope`) behaviour.

### Design (the fail-closed invariant)

`_certify_subject` now returns the whole parse (`_Subject`: `owner`, `phrase`, `frame`, `predicate`, `place`) instead of the subject noun phrase alone, and `_count_phrase` returns the count's location entity as a third value. In `_bind_group`:

1. **Noun phrase (unchanged):** every in-group member's noun phrase is equal, modifiers included, article dropped, plural-tolerant per word.
2. **Owner (unchanged, I4):** the target, every bound count and every group sentence state the same owner determiner, or none.
3. **Sentence slots (new):** every in-group sentence has one identical `(frame, predicate, place)`:
   - frame `noun` (bare NP or `there is/are` NP), `predicate` (copula + one adjective), `relation` (RELATION kind only), `has` (`<holder> has <NP>`);
   - `predicate` is the adjective token; the copula and its tense carry no identity;
   - `place` is the relation (`on`, `next to`, ...; an unsupported phrase keeps its own words) with the anchor phrase, or `("has", holder)`; one article is dropped and an owner determiner is kept (`on his table` differs from `on her table`).
   Two different frames cannot be compared slot by slot, so they refuse: `a cup` + `a cup is red`, `the table has a cup` + `a cup is red`, `a cup` + `a cup on the table`.
4. **Count location (new):** every bound count (in the group or outside it) has the same location (`on the X` or none). A located count totals that place only, so every group sentence must state the same place (`("on", X)`, i.e. an `on`/`on top of`/`onto`/`atop` relation to X). A placeless count totals the whole noun phrase; the one sentence key beside it describes members of that set and adds no object (this keeps C05, `two cups` + `cups on the table`, and the A4 base `the cup is red` + `two cups`).
5. Any difference in 3 or 4 refuses with `placement_target_ambiguous`. `validate_placement` rebinds through the same `_bind_group`, so a caller-built merged group is refused too.

Correction in Attempt 6: articles, copula tense, existence phrases and closed affirmative count tails carry no identity. A sentence's `has`/`have` holder is retained in its place slot. Count leads `has`, `have`, `with`, `is` and `are` imply an unbound holder or place and must refuse; owner determiners remain identity-bearing and are checked by I4. Plain count leads (`exactly`, `the`, ...) and the tails `are present` / `are playing together` preserve C05.

### Invariant to fix table

| Invariant slot (brief) | Before (A4) | Fix | Tracked evidence |
|---|---|---|---|
| owner/determiner | I4 owner set | unchanged; holder and anchor owners now also kept in `place` | `f1-owner-predicates`, `f1-holder-owner`, `f1-holder-owner-owned-cup`, `f1-anchor-owner` |
| full noun phrase, modifiers included | NP equality | unchanged | A4 rows; property (modifier slot) |
| predicate token | dropped (`_Subject(owner, words)`) | `predicate` slot, equal across the group | `f1-a-cup-red-blue*`, `f1-the-cup-red-blue`, `f1-dog-brown-white`, `f1-event-predicates`, `f1-tense`, `f1-number`; mutant m5 |
| `has` owner/host | dropped | `place = ("has", holder)` with holder owner and words | `f1-table-shelf-has`, `f1-alice-bob-has`, `f1-holder-*`; mutant m4 |
| location-tail entity | dropped by `_count_phrase` | count location returned; counts agree; a located count needs the same sentence place | `f1-count-two-places`, `f1-located-count-*`, `f1-outside-located-count-and-predicate`, `f1-placeless-and-located-count`; mutants m2, m3 |
| different frames | merged when NPs equal | frame is a slot; mixed sentence frames refuse | `f1-has-and-predicate`, `f1-bare-and-*`, `f1-existence-and-predicate`, `f1-relation-and-*`; mutant m1 |
| relation anchor | merged when `_bound_relation` names matched (owners stripped) | anchor phrase with owner in `place` | `f1-anchor-owner`, `f1-anchor-modifier`, `f1-relation-phrase` |
| article-only and count-path merges (keep) | merged | still merge | `_F1_MERGES` (8 rows), C05 bases, C02/C05 fixture ledgers |
| C02 one requirement (keep) | authorized | authorized | `a5-fixtures.json` |

Sibling sweep (my own, beyond the brief's pairs): tense, number and owner of the predicate; owner, modifier and number of the `has` holder; owner of the held NP; every pair of mixed sentence frames; relation anchor owner and modifier and the relation phrase; count location against another count, a sentence, an outside located count and a placeless count; a count beside two different predicates. All 30 rows refuse end to end and through validation of a caller-built merged group.

### Tracked tests changed or added

All narrowing; no expectation widened.

- Added `_F1_ROWS` (30 rows) with `test_c2r5_f1_two_described_objects_refuse_end_to_end` (all six stages through `_c2r_run`, codes exactly `placement_target_ambiguous`) and `test_c2r5_a_caller_built_merged_group_is_refused_by_validation`; a coverage test naming the six review pairs and every sibling class; `_F1_MERGES` (8 over-refusal guards: copula tense, `has` articles, existence lead, placeless count + `has`, count + predicate, located count + same-place relation, `on`/`on top of`, two counts at one place); `_certify_subject` slot table (11 rows); `_count_phrase` location test; the merge property.
- Changed because a bare noun beside another frame now refuses (Opus A4 F1 says this matches the existing `a cup` + `the red cup` refusal): `positive-6` of `_H_POSITIVES` and the `test_c2r3_controls_that_keep_authorizing` merge row now use `a cup is red` + `The Cup is red.`; `test_a9_merged_proposals_bind_when_each_requirement_names_the_target` uses `a cup is red` + `the cup is red`; the C02 branch of `test_review_c02_c05_synthetic_edits_and_irregular_plural` uses two spellings of one relation (`a balcony on the house`, `the balcony is on top of the house`) instead of `a balcony` + the relation; `_hosted_plan` (used by the support-assembly tests through `_support_request`) rests on the relation requirement alone (`a wooden table`, `a cup on the table`) instead of `cup_ledger()`'s `a cup` + relation pair; the I1 property uses four spellings of one predicate parse; the A4 NP-equality property puts both texts in the predicate frame.
- The merge property `test_c2r5_two_requirements_merge_only_when_they_describe_one_object`, `@settings(max_examples=300, database=None, deadline=None, derandomize=True)`: two descriptions drawn by the test from six frames (bare, existence, predicate, `has`, relation, count) with independent owner, article, modifier, kind, copula, predicate, holder (owner and word), relation phrase, anchor (owner and word), cardinal and location, fillers from pools or random a-z words; the second copies a random subset of the first's slots (in half of the examples always frame, owner and modifier), so single-slot near misses are common. The oracle is the generator's own record (`_f1_same_object`), not the parser: a group or an authorization implies one described object; one described object spelled with pool words must keep its group.

### Checks and exact commands

All via `.tmp/c2r/reports/a5_run.py` (canonical interpreter asserted, environment above, origin plugin `a5-origin_plugin.py` asserting `ASSERTED_IMPORT_ORIGIN`).

| Check | Command | Result |
|---|---|---|
| ruff | `python -m ruff check src tests scripts --no-cache` | All checks passed (`a5-ruff.log`) |
| ruff format | `python -m ruff format --check src tests scripts --no-cache` | 388 files already formatted |
| flake8 | `python -m flake8 src tests` | clean |
| mypy | `python -m mypy` | Success: no issues found in 155 source files |
| Focused files, once, serial, at the end | `python -m pytest tests/unit/test_missing_object_placement.py tests/unit/test_observation_audit.py -q` | **1456 passed** in 41.3 s (A4: 1374); `a5-focused-final.log` |
| Exploration (untracked, copied tree `explore-copy`) | every `c2r` test with all 15 tracked property settings rewritten to `max_examples=3000, derandomize=False` (`a5_explore.py`) | **501 passed** in 268 s, no finding; merge property: 22.3 % single-slot near misses (all refused), 4.2 % one object (all grouped), 0.02 % one object refused with a random non-pool filler (allowed by the oracle) |
| C02/C05 full fixture ledgers | `a5_run.py fixtures` (`a5_fixtures.py`: every requirement text verbatim, case policy, six stages) | C02 authorized, `balcony` total 1, indices [0]; C05 authorized, `children` total 3, indices [0, 1] (`a5-fixtures.json`) |

Preparation failures, not hidden: the first full run after the runtime patch had 20 failures, all the bare-noun-plus-other-frame merges listed above (now refusals by design) plus the hosted fixture that relied on one; the first property draft over-refused `a red cup` + `two red cups` because the target lacked the modifier (the harness target now names the first text's whole noun phrase) and `her red cup is red` (a pool collision: a predicate repeating a target word is a second mention, so the modifier and predicate pools are now disjoint); the first I1-property rewrite produced overlapping excerpts that the ledger rejects; the first fixture script omitted keep-box evidence (the `_c2r_run` keep boxes were added). After the mutants, differential and exploration, one runtime comment line was reworded ("grammar below" to "sentence grammar above"); the static checks and the final focused run are on the final bytes.

### Copied-tree mutants (`a5_mutants.py`, `a5-mutants.json`)

Fresh full copy (`src`, `tests`, `configs`, `prompts`, `contracts`, `pyproject.toml`, `.flake8`; no links), one changed merge line per mutant, `-k c2r5` only, origin asserted, restored byte for byte.

| Mutant | Change | Result |
|---|---|---|
| m1 | sentence slots not compared | killed, 51 failed (property included) |
| m2 | count locations not compared | killed, 5 failed (property included) |
| m3 | located count ignores the sentence place | killed, 7 failed (property included) |
| m4 | `has` holder dropped from the place | killed, 16 failed (property included) |
| m5 | predicate adjective dropped | killed, 21 failed (property included) |

The merge property alone fails under each of the five mutants. A1-A4 mutants were not replayed (`not_run`: their target lines are unchanged).

### Differential against `1011380` (`a5_diff.py`, `a5_probe.py`, `a5-differential.json`)

Base tree = full candidate copy with only `observation_audit.py` replaced by `git show 1011380:` (blob verified against `git rev-parse`), `prompts/` and `configs/` in both trees, origin asserted per process. Half of the ledgers are the F1 class (two or three requirements about one noun in random frames and slots, the later ones copying each slot of the first with odds 0.6, all proposed as that noun, context entities, counts, negatives and 5 % stray characters); the other half reuse the A4 mix.

| Seed | Evaluated | F1-class rows | Base authorized | Candidate authorized | Violations |
|---|---|---|---|---|---|
| 20261006 | 2,970 | 1,500 | 1,069 | 244 | **0** |
| 7 | 2,973 | 1,500 | 1,136 | 258 | **0** |

0 rows where the candidate authorizes and the base does not, or with another total. Harness or ledger-boundary errors (base 357 and 361, candidate 310 and 320) count as non-authorizations. The lost-versus-base counts (825, 878) are from a deliberately adversarial mix, not a production rate.

### Configuration audit

| Value or behavior changed | Configuration path | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Whole-parse merge: one sentence key `(frame, predicate, place)` per group | None; authorization invariant | `_bind_group` | None | `_F1_ROWS`, merge property, mutants m1, m4, m5 | safety-bound |
| Count location agreement and located-count place rule | None; authorization invariant | `_bind_group` | None | count rows, merge property, mutants m2, m3 | safety-bound |
| Frame names `noun`, `predicate`, `relation`, `has` | None; sentence grammar | `_closed_predicate`, `_certify_subject` | None | `_certify_subject` slot table | protocol-bound |
| `_COUNT_PLACE_RELATION = "on"` (count tail `on the X`) | None; count grammar | `_bind_group` | None | `_F1_MERGES` located count + relation, `f1-located-count-*` | protocol-bound |
| Article-only drop with owner kept (`_without_article`) | None; existing `_ARTICLES` | `_closed_predicate`, has holder | None | `f1-anchor-owner`, `f1-holder-owner`, `_F1_MERGES` article rows | protocol-bound |
| `_count_phrase` third value (location) | None; count grammar | trusted-count path unchanged | None | `test_c2r5_a_count_reports_its_location_entity` | protocol-bound |
| Test pools, rows, property settings and synthetic boxes | test-only | labelled doubles | test-only | the tests above | test-only |

No configurable or artifact-bound value, ignored setting, hidden material default or defect is introduced; no schema or profile changed.

### Residuals and PM decisions pending user review

- **N1 (named wrong-authorization residual, PM decision pending user review):** negating and plural-meaning adjectives in open modifier and predicate slots are certified like any other adjective (the brief's examples `a missing cup`, `the cup is absent`, `stacked cups`; siblings of the same class such as other negating or multiplicity adjectives were not enumerated). Attempt 5 neither adds nor removes this class: the open adjective slots are unchanged, and the new rule only compares them. Closing it needs a closed adjective vocabulary or a polarity check, a design change outside this attempt's scope. Mitigation: production and h200 profiles use `placement_approval: review_required`, so only the dev `approved_scope` path can authorize these.
- **N2:** the A4 Design sentence is corrected in place above (an outside count is compared with the target's nominal, not the group's NP).
- **Capability cost (narrowing, PM decision pending user review):** a bare-noun requirement beside a richer requirement of the same object now reviews, including the common ledger shape entity `a cup` + relation `a cup on the table` when both are proposed. This follows the brief's "different frames refuse" rule and the tracked `a cup` + `a red cup` refusal. Over-refusal on C01-C14 and on a synthetic single-object corpus was not re-measured (`not_run`); single-requirement plans and the C02/C05 fixture ledgers are unaffected.
- **Design choice to confirm:** a placeless count is the total of its noun phrase, so one sentence description beside it merges (C05, `two cups` + `cups on the table`, `two cups` + `the table has a cup`); two different descriptions beside it refuse.
- Unchanged residuals: R-a (synonyms and hypernyms), R-b (finite quantity vocabulary), the A4 plural subject without a count (total 1), H2 single-object autonomy.
- **Central docs not updated (docs once, at acceptance):** `docs/architecture.md:39,42` (add whole-parse grouping), `prompts/README.md:27`, `tasks/IMPLEMENTATION_PLAN.md`, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`, note index.

### not_run and cleanup

**not_run:** full suite and CI (PM-owned); Linux, GPU, cloud, live Qwen/SAM/editor/Gemini runs, quality and performance (out of scope or prohibited); installs, commit and push (prohibited); A1-A4 mutant replays (target lines unchanged); over-refusal re-measurement on C01-C14 and the synthetic corpus; fresh independent review (PM-owned); central docs.

**Cleanup.** `.tmp/c2r/a5-scratch/` (explore, mutant, diff-base and diff-cand copies, basetemps, fixtures, Hypothesis, mypy and tmp directories, probe JSONL) held 2,035 files and 227,565,045 bytes (about 217 MiB), no link or junction (walked without following links); deleted with `a5_freeze.py delete`, **227,565,045 bytes reclaimed** (`a5-cleanup.json`). No bytecode, pytest or ruff cache was created in the worktree. No process remains. The A4 manifest is preserved as `a4-candidate-manifest.json`.

### Lessons learned

- Certifying a whole sentence is not enough: the comparison key must be the whole certified parse. Every slot the parser consumes (predicate, holder, anchor, location) is identity unless the record says why not.
- A merge property needs near misses: drawing the second description as a copy of a random subset of the first's slots made 22 % of the examples single-slot differences, and the property alone kills every changed-line mutant.
- A property's pools must be disjoint from each other's roles (a predicate equal to a modifier is a second mention), or the over-refusal guard fails for an unrelated rule.

### Handoff

- **Current status:** REVIEWING. Attempt 5 (Opus 5.5, tier 3, attempt 1 of 4) closes F1 by comparing whole parses. Static checks clean; focused files 1456 passed; 5 of 5 mutants killed; exploration 501 passed; differential 0 violations in 5,943 ledgers; C02 and C05 authorize on their full fixture ledgers. Branch `c2r-20261003`, base `1011380`, nothing committed or pushed.
- **What was already done:** the whole-parse grouping in `src/image_correction/observation_audit.py`; the F1 rows, merge guards, slot table and property in `tests/unit/test_missing_object_placement.py`; harness, probes and logs under `.tmp/c2r/reports/` (scripts `a5_*.py`); scratch deleted; manifest frozen last.
- **What the next agent must do:** verify the manifest first (`python .tmp/pm-scripts/verify_any.py <worktree> .tmp/c2r/reports/candidate-manifest.json`, expect `bad 0`); review only the delta (the merge rule, the count-location rule and the changed expectations); the PM decides N1, the bare-noun capability cost and the placeless-count design choice, and updates the central docs once at acceptance.
- **What must not be repeated:** per-instance denylists; the full suite in a worktree; rerunning this differential, exploration or these mutants on unchanged bytes; closing N1 with a negator word list; any `.secrets` access, provider call, install, commit or push.

## Attempt 6 (tier 4, Astra 1)

### Task brief (copied from AGENT_TASK_TEMPLATE.md)

- **Task name:** R2 C2R Attempt 6, close nominal-identity classes F1 and F2.
- **Responsible role:** Implementer, Codex; user-assigned GPT-6 Astra, tier 4 attempt 1 of 3 under decision 135. No Claude agent definition applies; Fable is prohibited by decision 132.
- **Task difficulty and assigned model:** High-risk authorization delta; bounded implementation after PM triage of the three A5 reviews.
- **Reasoning effort and reason:** Careful class-level analysis of authorization comparisons; host effort selection is not independently attested.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** Eliminate holder/place count-lead loss and modifier plural conflation; preserve the A5 sentence slots and C02/C05 full-ledger positive paths.
- **Current status:** IMPLEMENTING; uncommitted A1-A5 candidate on `1011380`, branch `c2r-20261003`.
- **What was already done:** Read local and canonical rules, onboarding indexes, lessons, template, A5 task record and all three A5 reviews; inspected count, nominal, subject, group and rebind callers, tests and report harnesses. The existing independent Opus/Sol attack catalogues and PM triage define this repair; no new cross-family pre-mortem or review is claimed.
- **Scope and affected files:** `observation_audit.py`, `test_missing_object_placement.py`, this record; owned evidence under `.tmp/c2r/reports/`.
- **Expected output:** Class fixes, tracked end-to-end siblings/properties, serial checks, copied-tree mutations/exploration/differential, full fixtures and final manifest.
- **Acceptance criteria:** All user gates; zero new authorizations against `1011380`; C02 total 1 and C05 total 3.
- **Constraints and security cautions:** Canonical read-only venv; worktree writes only; scratch `.tmp/c2r/a6-scratch/`; no secrets, GPU, network, provider, Gemini, installs, commit or push. One pytest process at a time, no cacheprovider or xdist, unique basetemps, origin assertions.
- **What must not be repeated:** Unchanged historical probes/mutants/full suites. No edits to `visible_count` for refuted Gemini B. Central acceptance docs remain PM-owned (decision 113).

### Configuration impact

**None.** No service/backend, model identity, provider/endpoint/path, device/dtype/RAM/VRAM, concurrency/batch, geometry/inference/seed, retry/deadline, storage or lifecycle setting changes. Existing schema and profiles (including A4's capacity of one) remain byte-unchanged. This attempt removes five protocol grammar alternatives and narrows nominal comparison with a safety-bound head/modifier invariant; there is no deployer-configurable bypass. Harness paths/example budgets are test-only.

### Implementation plan and invariants

1. F1: remove `with`, `has`, `have`, `is`, `are` from the count-lead allowlist. These prove a holder/place exists but cannot bind it. Retained identity determiners are not plain leads: I4 still binds them. Track the 54-row sweep shape and additional sibling leads/count-count cases; add a lead slot to the merge property.
2. F2: centralize equality of normalized nominal tuples: identical non-head tokens, noun-number equivalence only at the last token. Use it in group source equality, target-head acceptance and count/anchor phrase acceptance; preserve refusal-oriented broad word matching. Track the six morphological pairs across six frames plus direct target/count comparisons, and independently draw modifiers and heads in a property.
3. N1: same-frame owner property with an equal-owner positive branch, so a frame refusal cannot mask it. N2: remove dead `cup_ledger`. N3: correct count-lead record/docstring.
4. N4: retain plain placeless counts beside one sentence (`two cups` + `Alice has a cup` totals 2): **PM decision pending user review**, explicitly directed by the current brief. Split place excerpts (`two cups` plus `on the shelf`) remain an out-of-scope residual: closing them requires source-span context. Open adjective polarity/multiplicity (A5 N1) remains out of scope.
5. Run formatting/static gates, both focused files once serially, 3-6 changed-line mutants and 3000-example non-derandomized new-property exploration on copies. Differential loads base production bytes via `git show`; full fixture check uses verbatim texts/policies with scripted MISSING addition observations (C05 literal unverifiable observation is not claimed to authorize).
6. Self-review every changed path/audit row, preserve small reports, clean owned scratch without following links, record bytes reclaimed, freeze manifest last excluding the standalone handoff, verify with PM `verify_any.py`.

### Invariant-to-fix table

| Invariant / finding | Implemented fix | Tracked evidence |
|---|---|---|
| F1: a count lead cannot discard a holder/place and become a scene total | Chosen option: **remove** `has`, `have`, `with`, `is`, `are` from `_COUNT_LEADS`. Plain leads remain; identity determiners retain the existing I4 checks. No unknown-holder fallback. | `test_c2r6_holder_lead_sweep_refuses_end_to_end`: 54 rows (five leads x five sentence frames x count inside/outside the group, plus four count/count pairs); `...holder_lead_full_context_refuses`: 15 parametrizations, each checks both a fragment plus shelf context and a full count sentence; the A5 merge property now independently generates count leads. |
| F2: every modifier agrees exactly after case/article normalization; only the head changes number | `_same_nominal` compares `[:-1]` exactly and uses `_same_word` only on `[-1]`. Group source phrases, `_is_head`, `_phrase_ends_with` (therefore count and anchor acceptance) all use it. Broad word-form screening used for refusals is unchanged. | `...modifier_siblings_refuse_end_to_end`: six pairs x six frames = 36; `...modifier_target_and_count_binding`: six direct target/count/phrase rows; `...modifiers_are_independent_of_head_property`; six positive singular/plural/case/article controls including `child/children`. |
| N1: owner comparison actually runs | Two predicate sentences with different copula tense, no count, ASCII case variants; mismatched owners refuse and identical owners authorize total 1. | Corrected `test_c2r_g1_every_grouped_requirement_property`, with a positive branch. |
| N2/N3: accurate code and record | Dead `cup_ledger()` removed; its stale test comment corrected; A5 count-lead claim corrected; `_bind_group` docstring qualifies plain leads and head-only number tolerance. | Static gates and source review. |
| N4 / Gemini B / retained A5 behavior | Plain placeless totals plus one sentence remain; `visible_count`, A5 frame/predicate/holder/place slots and config remain unchanged. | Three `...plain_count_with_one_holder_sentence_still_totals_two` controls; C02/C05 full fixtures; inherited-file hash check. |

### Exact environment and commands

All commands used `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` read-only, Python 3.12.10; pip 25.0.1 inside that venv; pytest 9.1.1, Hypothesis 6.168.3, Ruff 0.16.7, Flake8 7.3.0, mypy 2.3.1. `a6-environment.log` asserts package origin, disabled user site and bytecode. No external API or dependency was introduced.

The retained launcher `.tmp/c2r/reports/a6_python.ps1` sets `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, TMP/TEMP/TMPDIR `<worktree>/.tmp/c2r/a6-scratch/tmp`, Hypothesis storage `<scratch>/hypothesis`, mypy cache `<scratch>/mypy`. `a6_run.py` passes the canonical absolute interpreter to each child, uses `<copy>/src` for copies, and supplies the origin plugin. Each pytest has `-p no:cacheprovider -p origin_plugin -o pythonpath=<tree>/src --rootdir=<tree> --basetemp=<scratch>/basetemps/<label>-<pid>-<counter>`. The plugin asserts the exact package/module origins and redirects fixture scratch. No `-n`; no two pytest processes overlapped.

Executed (each script below is under `.tmp/c2r/reports/`, launched with the above launcher):

- `a6_run.py format`: `python -m ruff format src/image_correction/observation_audit.py tests/unit/test_missing_object_placement.py --no-cache`.
- `a6_run.py checks`: `python -m ruff check src tests scripts --no-cache`; `python -m ruff format --check src tests scripts --no-cache`; `python -m flake8 src tests`; `python -m mypy`.
- `a6_run.py final`: `python -m pytest tests/unit/test_missing_object_placement.py tests/unit/test_observation_audit.py -q` plus the origin/cache/temp options above, **once**, serially.
- `a6_run.py quick -k c2r_g1_every_grouped_requirement_property`: changed-property follow-ups only. Final log copied to `a6-owner-final.log`; failed preparation retained as `a6-owner-preparation-failure.log`. `a6_delta_checks.py` reruns Ruff/check-format/Flake8 only on the changed test file.
- `a6_run.py fixtures`: `a6_fixtures.py`, full C02/C05 fixture texts and case policies, six-stage CPU contract path. C05's two added-object observations are scripted MISSING; the literal fixture `unverifiable` event still is not claimed to authorize.
- `a6_mutants.py`: six mutants on one fresh copy, each restored byte-for-byte, only its focused `-k` selection (below), origin asserted. No old mutants replayed.
- `a6_explore.py`: fresh copy, only the modified owner/merge properties and new modifier property, `max_examples=3000, database=None, deadline=None, derandomize=False`, `--hypothesis-show-statistics`. Other rewritten decorators on the copy are not selected or run.
- `a6_diff.py 3000 202610036 61`: two new 3000-ledger seeds plus 90 deterministic F1/F2 rows per seed; serial candidate/base evaluations. All 213 tracked production files under `src`, `configs`, `prompts`, `contracts` in the base copy are loaded by `git show 1011380:<path>`. `observation_audit.py` Git blob recomputed and verified as `3e13f246556959a3ff61369fca585cac90e4aeb5`; base SHA256 `88f201476f22dc785cd41cf483f07b2cc2deb40177cea7f395050646da47fd0c`. Candidate/source imports are asserted in the probe.
- `a6_identity.py`: inherited config/schema/profile, observation tests and rules match the incoming A5 manifest; rules remain byte-identical. `git diff --check`: clean (Git reports only its normal task-file CRLF conversion warning).

### Checks, preparation failures and result classes

| Check | Result | Evidence under `.tmp/c2r/reports/` |
|---|---|---|
| Canonical interpreter/pip and import origin | passed | `a6-environment.log`; per-child origins in each pytest/probe log |
| Ruff / format / Flake8 | clean across configured scope; final owner-test delta clean | `a6-ruff.log`, `a6-format-check.log` (388 files), `a6-flake8.log`, `a6-owner-{ruff,format,flake8}.log` |
| mypy | clean, 155 source files | `a6-mypy.log` |
| Both focused files once, serial | **1576 passed, 1 failed** (test-only owner positive expectation, corrected below); runtime bytes unchanged afterwards | `a6-focused-final.log` (128.83 s) |
| Corrected owner property | **1 passed**, 1559 deselected; all unchanged passes above reused, not replayed | `a6-owner-final.log` (4.63 s) |
| Full fixture ledgers | C02 `balcony`, total 1, authorized; C05 `children`, total 3, authorized | `a6-fixtures.json`, `a6-fixtures.log`; unit/mock_contract |
| Inherited schema/profile/rules identity | seven files match incoming A5 manifest | `a6-source-identity.json` |
| Mutations | **6/6 killed by assertion failures** | `a6-mutants.json`, six logs; unit/mock_contract |
| Differential | **0 new authorizations or changed authorized totals** | `a6-differential.json`; unit/mock_contract, not quality/live evidence |

The focused run's sole failure was in this attempt's new positive assertion for the owner property: the generated determiner `my` is valid in a nominal but not an existing count lead, so `my two cups` already refuses. Removing the unrelated count made the property test the owner rule directly. Its first targeted follow-up then exposed the pre-existing full-width style variant, which properly fails the alphabet gate. The final property uses ASCII case variants only, retains the whole owner domain and has a passing positive branch. These were test-oracle mistakes, not runtime defects; no acceptance rule was widened. Both failures are retained. Only that changed property and its test-file static gates were repeated. For PM lessons at acceptance: isolate a guard's property from earlier grammar/alphabet gates before asserting positive outcomes.

### Mutation detail

| Mutant | Changed behavior | Focused selection | Assertion failures |
|---|---|---|---|
| M1 | restore `has`, `have`, `with` count leads | `c2r6_holder_lead` | 41 |
| M2 | restore `is`, `are` count leads | `c2r6_holder_lead` | 27 |
| M3 | pluralize modifier tokens in `_same_nominal` | `c2r6_modifier` | 43 |
| M4 | bypass group nominal comparison | `c2r6_modifier_siblings` | 30 |
| M5 | restore tokenwise plural matching in `_is_head` | `c2r6_modifier_target` | 6 |
| M6 | restore tokenwise plural matching in `_phrase_ends_with` | `c2r6_modifier_target` | 6 |

Final restored runtime SHA256 is `d491d0cf8b2404c239fc8906634f40528544c57e071817d622e3e720a593c3ed`, identical to the worktree candidate. No collection-error or crash-only kill is counted.

### Differential detail and limits

6,180 input rows across two seeds (6,000 generated plus the 54 holder and 36 modifier rows repeated per seed); 71 no-proposal rows excluded, leaving **6,109 evaluated**. Base authorized 2,328, candidate authorized 471; **0 candidate-only authorizations and 0 changed authorized totals**, 1,857 base authorizations now refuse. This deliberately hostile mix is not a production over-refusal rate. Harness/ledger/reply boundary exceptions: base 639, candidate 588; recorded as non-authorizations, never counted as passes. Every candidate authorization was compared even when base raised an exception. Independent tracked refusal tests, rather than a clean differential alone, establish closure of the two inherited classes.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Allowed count leads (five alternatives removed) | None; parser grammar | `_count_phrase` whole-lead membership; existing I4 determiner checks unchanged | None: no deployer setting | 54 holder sweep, 15 double full-context cases, merge property; M1/M2 | protocol-bound |
| Nominal modifiers exact, head number-tolerant; slices `[:-1]` / `[-1]` and nonempty guard | None; identity invariant | `_same_nominal` | None | 36 siblings, independent-modifier property, six article/case/head positives; M3 | safety-bound |
| Group source nominal equality | None; identity invariant | `_bind_group` and validation rebind | None | merged hostile reply validation plus full reconciliation; M4 | safety-bound |
| Proposal head nominal acceptance | None; identity invariant | `_is_head` through `_certify_subject` | None | direct modifier target tests; M5 | safety-bound |
| Count / anchor nominal acceptance | None; identity invariant | `_phrase_ends_with`, `_same_phrase`, `trusted_count`, existing anchor caller | None | direct count tests; head-number positives and existing focused anchor tests; M6 | safety-bound |
| Existing slots, owner sets, numeric bounds, word forms, relation constants, visible count and profile capacity | Existing A1-A5 paths; **unchanged in A6** | Existing validators and callers unchanged; inherited config bytes verified | Existing profiles unchanged | Focused unchanged passes reused; C02/C05 positives; A1-A5 audit rows remain applicable | Existing protocol-bound/safety-bound categories retained; user settings remain configurable |
| Test surface pools, row count 54, scripted boxes/counts, `300` CI examples, `3000` exploratory examples, seeds and scratch paths | Test-only | Labelled CPU doubles, generated independent oracle, origin/containment assertions | Test-only | Unit/property/differential/mutation logs | test-only |

No changed user-controlled value needs an override test because none was introduced. No hidden default, ignored field or unclassified retained literal in the A6 delta. No model/provider/resource/device/lifecycle behavior changed. A4's capacity restriction and its PM decision status remain inherited, not newly approved here.

### Self-review

| Dimension | Reviewed result |
|---|---|
| Correctness and class scope | Both PM-triaged causes narrowed with shared invariants, not token-specific modifier denylists. `_same_nominal` implies equal length through equal modifier slices and requires both heads. |
| Edge/failure paths | Empty nominals refuse; modifier changes fail group and direct binding; counted and sentence targets rebind in validation; whole lead strings must be allowlisted. |
| Authorization/evidence | Full six-stage tests include caller-built merged hostile replies after planning refusal; no fabricated successful decision bypass is introduced. No evidence or stale registry is rebound. |
| Configuration/literals | Row-by-row audit above; schema and profiles hash-equal to incoming A5 bytes. |
| Security/lifecycle/platform | Pure parser/comparison delta; no new I/O/process/device API, credential access, provider use or OS-specific runtime branch. Windows CPU only. |
| Tests | Mutation kills exercise each edited decision point; properties draw slots independently; matching-owner and head-number positive branches prevent vacuous over-refusal claims. |
| Docs/claims | Corrected N3, recorded N4 and both residuals; central acceptance docs remain PM-owned. The failed preparation is explicitly retained. |

### Residuals and not_run

- **PM decision pending user review:** retain plain placeless count plus one sentence, including `two cups` + `Alice has a cup` => total 2 (N4), as expressly directed by the brief.
- **Residual, out of scope:** a planner puts the location in another excerpt (`two cups` plus `on the shelf`). The count excerpt alone has no lead witness; source-span context needs a separate task. No claim of closure.
- **Residual, out of scope:** open modifier/predicate polarity and multiplicity (`a missing cup`, A5 N1). No adjective lexicon introduced or new grammar advertised.
- **Gemini B:** refuted; `visible_count` already counts every instance. Not changed.
- **not_run:** full suite/worktree, CI, Linux, GPU, network/providers/Gemini, live Qwen/SAM/editor inference, visual acceptance, quality/performance, installs, commit/push; forbidden or PM-owned. Independent post-fix reviews and new cross-family pre-mortem are not conducted or claimed. The existing review catalogues and explicit PM triage were reused.
- **not_run:** unchanged historical mutants/probes, duplicated full focused run after the owner-only test correction, unrelated property exploration; redundant under decisions 111/120. Central docs/status/snapshot/lessons integration is deferred under decision 113.

### Property exploration and completion evidence

`a6-explore.log`: **3 passed, 1557 deselected**, 81.62 s, fresh copied tree with the exact candidate runtime origin asserted. Each selected property reached its 3000-example limit with `derandomize=False`, `database=None`, no deadline:

| Property | Passing / failing / invalid examples | Scope |
|---|---|---|
| `test_c2r_g1_every_grouped_requirement_property` | 3000 / 0 / 0 | Owner guard in one frame; positive equality branch included |
| `test_c2r5_two_requirements_merge_only_when_they_describe_one_object` | 3000 / 0 / 1631 | Whole-slot merge with holder/place count leads added; duplicate rendered texts rejected by `assume` |
| `test_c2r6_modifiers_are_independent_of_head_property` | 3000 / 0 / 2703 | Modifier tokens drawn separately from each other and from the head; equal modifiers excluded by `assume` |

Invalid draws are not counted as passing examples. This is generated CPU contract evidence, not a claim of complete natural-language coverage.

`a6-differential-detail.json` adds input/output hashes and boundary exception categories without rerunning any case. For **all 90 deterministic class rows**, per seed, base authorizes 90 and candidate authorizes **0**, with **0 harness errors** on either side. Random-case exceptions are ValidationError, ObservationAuditError or StopIteration; those remain reported non-authorizations.

### Cleanup and final integrity

After every owned subprocess returned, a process inventory found no remaining Python process. Scratch inventory walked without following links; it found no symlinks or junctions. Cleanup verified the exact resolved worktree-contained path and root, then deleted `.tmp/c2r/a6-scratch/`: **1,952 files, 227,008,703 bytes reclaimed**, `exists_after: false`. No owned scratch remains; inherited work and evidence were not deleted. Small cited A6 scripts/logs/JSON reports remain under `.tmp/c2r/reports/` (`a6-cleanup.json`). No server or worker was started.

Final freeze command: canonical interpreter, disabled user site/bytecode and project-local environment, `python .tmp/c2r/reports/a6_freeze.py freeze`. It preserves the incoming A5 manifest, hashes candidate source/tests/task record plus stable evidence, and excludes standalone handoffs and the self-referential final verification output. Then `python D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\pm-scripts\verify_any.py <worktree> .tmp/c2r/reports/candidate-manifest.json`; **the actual result in `a6-verify.log` and `a6-verification.json` is authoritative**, not this pre-freeze statement. No candidate byte is changed after freezing.

### Completion report and handoff

- **Work completed:** F1/F2 class narrowing in `observation_audit.py`; tracked class sweeps/properties and N1/N2 changes in `test_missing_object_placement.py`; this A6 record and owned reports. No A6 schema/profile change, dependency change, commit or push.
- **Result and evidence:** Configured static gates clean. Both focused files ran once: 1576 passed with one test-oracle failure; that property was corrected and passed in isolation, with static checks on its final bytes. Six mutants killed; three 3000-example explorations passed; 6109 evaluated differential rows have zero new authorizations/changed totals; all 90 deterministic class rows refuse without harness errors. C02/C05 full fixture texts/policies authorize 1/3 with the documented observations.
- **Important changes and reasons:** Removed unbound holder/place leads rather than inventing a holder binding. One nominal comparator keeps number matching at the noun head consistently across source, target and count paths. Retained N4 under the explicit brief; refuted Gemini B unchanged.
- **Problems, risks and remaining work:** The split-place excerpt and open-adjective residuals remain; PM review and integration required. The two owner-property setup failures and their prevention lesson are recorded above. No live/visual/performance claim.
- **Current status:** REVIEWING; implementation and bounded CPU checks complete, ready for independent delta review, **not release acceptance**. Branch `c2r-20261003`, HEAD/base `1011380`; the original six Git-modified candidate files remain, of which A6 changes only runtime, placement tests and task record. No commit/push.
- **What was already done:** Class fixes, 54-row holder sweep plus context siblings, 36-row modifier sweep plus direct bindings/positives, corrected owner property, all scoped gates and configuration audit, scratch cleanup. Use final manifest verification as the integrity gate.
- **What the next agent must do:** Verify `candidate-manifest.json` first with the PM verifier; review only F1/F2/N1-N4 delta and its audit, sample frozen evidence, and independently review authorization narrowing. PM owns acceptance, central docs/status/snapshot/lessons, N4 and residual decisions, integration and later CI/live gates.
- **What must not be repeated:** No unchanged full focused run, historical mutants/probes, redundant lint/type checks or provider calls. Do not relabel the initial focused run as wholly passing, the C05 literal unverifiable observation as authorizing, this generated evidence as live/quality acceptance, or the split-excerpt/adjective residuals as fixed. No secrets, GPU/network/install, commit or push.

## Acceptance

**2026-10-03: PM accepted Attempt 6.** Sol 6.1 and Gemini both returned READY, and the final Opus 5.5 integration review (decision 135) returned READY with no P0-P2 findings. The review files are archived under `.tmp/pm-archive/c2r/`, which is not tracked. Central documentation is updated once under decision 113. The candidate was committed on branch `c2r-20261003` (base `1011380`) and merged into main. Acceptance covers the bounded source/CPU contract delta and the documented residuals; it is not live or GPU acceptance.

### Accepted residuals and decisions

- **N1-residual:** negating or plural-meaning adjectives in open slots (`a missing cup`, `stacked cups`) still authorize, as base does. This is a **wrong-authorization residual**. Production and h200 use `review_required`; **PM decision pending user review**. This name distinguishes the residual from A6's fixed N1 owner-property test issue.
- **Split-place excerpt:** a count of `two cups` with `on the shelf` in a separate excerpt remains unresolved. The count excerpt alone does not bind the separate place; closure requires source-span context work.
- **Sol F4 product gap:** `review_required` never executes missing-object placement, even after human review. A user decision is needed after R2; that policy is a mitigation for autonomy, not a completed reviewed-placement workflow.
- **N4:** approved by the user in **decision 136**. A plain placeless count plus one sentence description, such as `two cups` + `Alice has a cup`, retains total 2. This approval supersedes the pending-user-review status in historical attempt sections.
- **Capability cost:** a bare noun next to a richer sentence about the same object goes to review because the sentence frames differ. No over-refusal rate or production quality claim is made.

### Configuration impact and audit

This acceptance task changes documentation and records only. Runtime, tests, schema and profiles retain their accepted bytes. The table below records the inherited configuration delta rather than introducing a new setting.

| Configuration path | Validation | Example or profile | Override or failure test (reused evidence) | Literal class |
|---|---|---|---|---|
| `placement_planning.max_placements_per_audit` | `PlacementPlanningSettings`, `config.py`: `StrictInt`, `Field(ge=1, le=1)`; values outside 1 refuse | `external-qwen.example.yaml` and `services/correction.example.yaml`: 2 -> 1; `dev.yaml`: already 1 | `test_c2r4_h2_placement_capacity_is_pinned_to_one_object`: 0/2/3/8 refuse, 1 passes and reaches `PlacementLimits`; profile round trips, schema-bound test and A4 M7/M8 evidence | safety-bound (the schema accepts only 1) |

Whole-sentence and head-only identity comparisons remain safety-bound; closed grammar/alphabet constants remain protocol-bound; fixture counts and differential budgets are test-only. No new runtime literal is introduced. The row-by-row A4-A6 audits and their tests above remain the detailed evidence.

### Documentation verification and freeze

Changed Python files for this acceptance task: none. Ruff check and format-check run on empty stdin because the acceptance Python delta is empty; this validates tool invocation only, and accepted Python checks are not replayed. Added Markdown link targets are checked locally. The candidate manifest is re-frozen with the Attempt 6 freeze tool, extending its explicit document inventory in memory, and verified with the canonical interpreter and PM `verify_any.py`; results are in `.tmp/c2r/reports/acceptance-checks.json` and `acceptance-verification.json`. No scratch tree is needed or retained (0 bytes reclaimed). Runtime and test hashes are compared with the incoming manifest. No network, GPU, install, secret access, commit or push occurs.

### Handoff

- **Current status:** ACCEPTED by the PM; central docs updated once; uncommitted integration candidate frozen on `c2r-20261003` / `1011380`.
- **What was already done:** documented the final single-group, whole-sentence, count-lead, head-only plural, closed-alphabet and owner rules; recorded the chain, configuration delta, residuals and reused zero-widening/C02/C05 evidence.
- **What the next agent must do:** verify the manifest before PM integration; preserve the residual decisions and resolve N1-residual and Sol F4 with the user at the recorded decision points. Integration, final qualification and publication remain outside this task.
- **What must not be repeated:** runtime or test edits in this acceptance task, unchanged CPU suites/differentials/mutants, repeated central-doc updates without a new delta, token denylists or mixed-frame relaxation, secret access, network/GPU/install actions, commit or push.

## Attempt 7 (tier 4, Astra 2): N1 modifiers

### Task brief (copied from AGENT_TASK_TEMPLATE.md)

- **Task name:** R2 C2R-N1, decision 137.
- **Responsible role:** Developer / AI Engineer under PM delegation.
- **Task difficulty and assigned model:** High-risk authorization; Codex GPT-6 Astra, tier 4, chain attempt 2 of 3; no Fable.
- **Reasoning effort and reason:** Inherited session setting; fail-closed authorization requires whole-path analysis, independent input properties and differential evidence.
- **Preloaded skills:** Repository `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md` checklists.
- **Objective:** Permit open-slot modifiers only from explicitly certified closed classes; all other modifiers route to review.
- **Current status:** REVIEWING; branch `c2n1-20261003`, base `e5d7119`, initially clean.
- **What was already done:** Read rules including bug-class discipline, task acceptance/A6, pre-mortem, template, lessons, runtime parsers/binding/callers, test composition helpers and C02/C05 fixture texts. Parent project rules are byte-identical to this worktree.
- **Scope and affected files:** `observation_audit.py`, placement tests and tracked test data, this task record, small local reports. Central documents remain PM-owned under decision 113.
- **Expected output:** Narrowing-only candidate, tracked pre-mortem rows, properties, full-ledger fixture evidence, copied-tree differential/mutants, checks, cleanup and frozen manifest.
- **Acceptance criteria:** All ten gates in the user brief; no new authorization; C02/C05 totals 1/3 and N4 total 2 retained.
- **Constraints and security cautions:** Canonical read-only venv; worktree-local temp/cache; serial pytest; no secrets, GPU, network, providers, Gemini, installs, commit or push.
- **What must not be repeated:** Prior attempts' broad sweeps/mutants; historical evidence rebinding; full suite or live calls.

### Configuration impact

**None.** This change narrows deterministic placement authorization, not deployment. It adds no service/backend or user-controlled value: model family/variant/task/format, providers/endpoints/artifacts, device/topology/dtype/RAM/VRAM, workers/concurrency/batch, geometry/inference/seed, retries/deadlines, storage and lifecycle are unchanged. `config.py` and all profiles remain unchanged. The closed vocabulary is a safety invariant, deliberately not configurable; operators cannot enable arbitrary modifiers. Its diagnostic code is protocol-bound.

### Implementation plan

1. Keep A5/A6 parsing and comparison semantics intact. Add a safety-bound modifier vocabulary and a separate authorization check over the parsed target, counted noun, sentence noun, predicate, holder/anchor and exempt measure subject. Apply it to target-related outside requirements too.
2. Convert all 68 pre-mortem attacks and 18 capability rows to tracked, identified data; document disagreements rather than widening the old grammar. Add sibling slots, exact-member controls and independent Hypothesis generators.
3. Verify full C02/C05 ledgers and N4; preserve the distinction between synthetic missing observations and C05's fixture `unverifiable` observation.
4. Build a full tracked base tree with `git show e5d7119:<path>` (excluding secret paths without opening them), run identical six-stage differential inputs against base/candidate, and enumerate every lost authorization.
5. Run 3000 non-derandomized examples per new property, 3-6 focused copied-tree mutants with asserted origins, configured static checks and the two focused files once serially.
6. Self-review, complete the configuration audit and one-page handoff, remove owned scratch without following links, freeze the manifest last and run the PM verifier.

### Invariant to fix and design decisions

| Invariant | Fix and evidence |
|---|---|
| Every open modifier token is certified | `_PLACEMENT_MODIFIER_CLASSES` contains 54 exact spellings; `_modifiers_certified` checks **all** pre-head tokens, not just the first or last. Independent inventory/member tests and M1 cover the rule. |
| Sentence and compound positions are equally constrained | `_subject_modifiers_certified` covers the subject/object phrase, predicate and holder/anchor; `_bind_group` also checks the proposal target, count noun, count location and exempt measure subject. Nine-slot sibling sweep. |
| A target-related outside requirement cannot smuggle an uncertified predicate | `_bind_group` certifies its full parse and modifiers even when it has no proposal. Unknown parses still use `COUNT_UNESTABLISHED`; a parsed non-member uses `MODIFIER_UNCERTIFIED`. M5 and outside-slot properties. |
| A reply cannot authorize after planning refused | The same `_bind_group` gate runs in `validate_placement`; each new hostile table/slot test still parses a caller-built reply, validates, finalizes, assembles and reconciles it. |
| No widening; preserve A5/A6 semantics | Existing parsers, `_same_nominal`, owner sets, count leads and head-only plural functions are unchanged. Checks only add refusal. Relation, alphabet and invalid-count diagnostics retain precedence. Differential reports zero new authorizations/changed authorized totals. |
| Keep required capability | C02/C05 full source spans, IDs, mandatory flags, policies and all requirement texts replay with totals 1/3 under explicit synthetic missing observations; N4 retains 2. This is CPU contract evidence. |

`trusted_count` and the existing grammar helpers remain parsers, not independent authorization grants. They are intentionally not widened or recertified through a new vocabulary; the shared authorization boundary applies the safety gate after parsing. No model/provider call is involved.

### Pre-mortem disposition

All **68 attack inputs** (A01-A68) are preserved verbatim in `tests/fixtures/c2n1_modifiers.json` and exercised through the six real composition stages by `test_c2n1_premortem_attack_table`, including a caller-built merged group after refusal. All refuse both planning and hostile validation. Cases already outside the grammar/alphabet continue to use their earlier refusal. Independent nine-slot rows ensure the new gate is exercised without an unrelated parser/owner failure masking it.

All **18 capability inputs** are preserved in the same data. Sixteen authorize their stated totals; C07 and C18 are explicitly tracked refusals, not skips:

| Pre-mortem assertion | Verified disposition / disagreement |
|---|---|
| Capability C07: `A wooden chair is by the window.` authorizes | Disagree. `by` is absent from the existing placement relation grammar. Base and candidate refuse; adding it would widen A5 and the differential. `wooden` itself passes all nine member controls. |
| Capability C18: `There is a red mug.` + `The desk has a red mug.` merges | Disagree. Noun/existence and has are different A5 frames. Base and candidate refuse; a certified colour does not equate the frames. |
| C02 needs only `coherent`; its measure is unaffected | Incomplete. The full ledger also has `lakeside` as the measure subject's modifier. It is certified explicitly; no exception bypasses that slot. |
| C05 has no other relevant text and authorizes unconditionally | Incorrect. The full ledger includes `The three children are playing together.` (closed counted-event tail) and global yard context. Its literal event observation is **unverifiable**, which still reviews on both base and candidate. The synthetic all-missing path is the authorizing total-3 control; no fixture observation was silently rewritten. |
| N4 authorizes unconditionally | Only under the unchanged policy, binding and geometry gates. Three tracked lead variants retain total 2 under approved scope. |
| `round` is an available shape modifier | Already reserved by `_NOMINAL_FUNCTION_WORDS`; not enabled. `circular` covers the physical shape class. |
| Other proposed vocabulary is automatically safe | Disagree; proposed members are independently reviewed below. Paper/canvas, miniature, clean/weathered/carved and standard are not admitted. |
| A03, A10-A13, A15-A16 universally assert absence | Their natural-language descriptions are too strong: a lost dog, cleared plate, empty vase, vacant chair, bare wall or severed/detached item can exist. The required **refusal** is retained because the modifier is uncertified, not because those sentences prove non-existence. |
| A19-A20, A22, A25 universally violate a real-object requirement | A fake/toy/painted/drawn object may itself be requested; `painted` can describe a paint-covered physical object. Refusal follows the user-selected conservative representation boundary, not an invented real-object requirement. |
| A33 always means exactly two beds; A41 always implies multiple separate objects | `twin` can describe bed size; a pair of glasses can denote one artifact. Quantity/representation ambiguity stays reviewable; no cardinal is inferred. |
| A46 unseen implies absence | It does not establish absence; still uncertified and refused. |
| All remaining attack rationales are grammar proofs | No such claim. A01-A68 are regression inputs; the invariant is exact membership plus existing whole-parse gates, not a semantic denylist derived from their English explanations. Case variants use existing case normalization; A51 full-width spelling refuses the raw alphabet before normalization. |

The sketch's “lemma” language is replaced by **tokens**: exact normalized spellings only. No stemming, morphological expansion or head-plural rule is applied to modifiers.

### Certified classes and every member

These are reviewed lexical safety choices for this bounded parser, not a claim that English polysemy is solved. Each member describes a physical property/location without requiring absence, representation or quantity. Every runtime spelling and class label below is **safety-bound**. Membership does not override the existing grammar, alphabet, ownership, count, slot equality or geometry gates. Heads remain open under the existing A5/A6 rules; only the final noun head can use plural equivalence. No new stemming or Unicode normalization is introduced.

| Class | Size | Why this class is admitted |
|---|---:|---|
| Colour | 15 | Surface colour does not by itself remove, depict or multiply its subject. |
| Material | 12 | Substance/physical appearance; no replica, toy, fictional or depiction terms. |
| Size | 10 | Physical dimensions, never a cardinal or plural quantity. |
| Shape | 8 | Physical shape, excluding collective layouts such as stacked or paired. |
| Finish | 5 | Surface texture/finish, excluding removal, damage or representation. |
| Integrity | 3 | Affirmative physical integrity; coherent is required by C02. |
| Location | 1 | The C02 measure subject uses lakeside; no generic location vocabulary is inferred. |

| Class | Member | Member-specific justification |
|---|---|---|
| colour | `red` | red hue. |
| colour | `blue` | blue hue. |
| colour | `green` | green hue. |
| colour | `yellow` | yellow hue. |
| colour | `black` | black colour. |
| colour | `white` | white colour. |
| colour | `gold` | gold colour or metallic substance, both non-privative. |
| colour | `silver` | silver colour or metallic substance, both non-privative. |
| colour | `navy` | dark blue colour. |
| colour | `gray` | gray colour spelling. |
| colour | `grey` | grey colour spelling. |
| colour | `brown` | brown hue. |
| colour | `purple` | purple hue. |
| colour | `pink` | pink hue. |
| colour | `orange` | orange hue. |
| material | `wooden` | made of wood. |
| material | `wood` | wood substance adjunct. |
| material | `metal` | metal substance adjunct. |
| material | `metallic` | metal composition or appearance. |
| material | `glass` | glass substance adjunct; glasses is not admitted. |
| material | `ceramic` | ceramic substance. |
| material | `plastic` | plastic substance. |
| material | `leather` | leather substance. |
| material | `stone` | stone substance. |
| material | `brick` | brick substance; does not establish a brick count. |
| material | `cotton` | cotton fibre substance. |
| material | `silk` | silk fibre substance. |
| size | `small` | small extent. |
| size | `large` | large extent. |
| size | `tall` | vertical extent. |
| size | `short` | short extent. |
| size | `wide` | width extent. |
| size | `narrow` | narrow width. |
| size | `thick` | thickness extent. |
| size | `thin` | thin extent. |
| size | `tiny` | very small extent. |
| size | `huge` | very large extent. |
| shape | `circular` | circular outline. |
| shape | `square` | square outline. |
| shape | `rectangular` | rectangular outline. |
| shape | `oval` | oval outline. |
| shape | `triangular` | triangular outline. |
| shape | `flat` | planar shape. |
| shape | `curved` | curved shape. |
| shape | `peaked` | peaked shape; does not admit the unrelated unsafe cap-fixture clauses. |
| finish | `smooth` | smooth surface. |
| finish | `rough` | rough surface. |
| finish | `polished` | surface finish without depicted-object semantics. |
| finish | `matte` | non-glossy finish. |
| finish | `glossy` | glossy finish. |
| integrity | `coherent` | structural coherence, required by actual C02 balcony text. |
| integrity | `intact` | affirmative structural integrity. |
| integrity | `solid` | solid structure/substance; no multiplicity. |
| location | `lakeside` | adjacency to a lake, required by C02 measure subject; does not assert object count. |

Total: **54 distinct spellings**. All 54 have independent tracked expected spellings and authorize in all nine tested slots (486 positive controls). Excluded pre-mortem proposals: `paper`/`canvas` may describe representations; `miniature` may name a scale representation; `clean`, `weathered`, `carved` can imply content removal, damage or a represented figure; `standard` is an unspecified normative identity; `round` was already a function word in the closed grammar and is not newly enabled. `present` remains certified only in the existing count-tail production, not as an open modifier. Broader actions/condition/location modifiers (`smiling`, `sleeping`, `chipped`, `antique`, `left`, `right`) deliberately review. These are capability costs, not claims that those words universally negate existence.

### Properties, fixtures and differential

- `test_c2n1_property_independent_modifier` draws ASCII words independently of the runtime vocabulary (arbitrary 1-14 letter strings plus a small independent mixed safe/unsafe seed pool), chooses nine slots, four heads and case. A successful authorization implies membership in an independent expected vocabulary.
- `test_c2n1_property_insertion_never_widens` first proves its certified base authorizes, inserts a non-member before or after the certified token in all nine slots, and requires both planning and final authorization to refuse. This includes multi-token predicates, which the unchanged grammar refuses before vocabulary classification.
- Final exploration: **3000 passing / 0 failing / 0 invalid** for independent modifiers; **3000 passing / 0 failing / 290 invalid** for insertion. Invalid draws are excluded by `assume` and do not count toward 3000. `derandomize=False`, `database=None`, `deadline=None`; exact statistics in `explore-final.log`. The default tracked tests stay derandomized at 300 examples.
- Four full-fixture tests preserve C02/C05 original prompts, exact source excerpts/offsets and hashes, IDs, mandatory flags, every requirement and fixture policy in a synthetic trusted replay. Synthetic missing observations yield C02 **1**, C05 **3**. Literal fixture observations yield C02 **1**, C05 **review**, identically on base. Separate original full-text fixture controls and N4 pass. Neither synthetic observations nor synthetic boxes are live evidence.
- Base is **`e5d7119ff68585a58e4701b4fe49087bf530df6b`**. `build_base.py` materialized **844 non-secret tracked files**, each with `git show e5d7119:<path>`, into a full tree; secret paths were excluded without opening them. `base-tree.json` records every copied hash. Only the external test driver file/data were supplied from the candidate afterward; runtime/configuration base bytes remained intact. Each evaluator asserts its exact `observation_audit` source origin.
- Final differential: **4066 evaluated, 0 harness errors, 0 new authorizations, 0 changed authorized totals**. Base authorized 3709; candidate 1335; **2374 removals**. `differential-final.json` binds the final runtime SHA-256 and exact input digest. `differential-removed-final.json` enumerates **every removal in this corpus**, with the exact input, base result, candidate result/refusal codes and reason. Finite probing is not exhaustive natural-language proof.

| Differential stratum | Cases | Base authorized | Candidate authorized | Interpretation |
|---|---:|---:|---:|---|
| Certified vocabulary x nine slots | 486 | 486 | 486 | No loss in the designed classes. |
| Non-certified vocabulary x nine slots | 468 | 452 | 0 | Expected N1 removal; 16 already refused by old grammar. |
| Pre-mortem attacks + capabilities | 86 | 56 | 16 | Removes 40 previously authorizing attacks; retains all 16 base-authorizing capability rows. |
| Independent seeded multi-token/case combinations | 3000 | 2709 | 828 | Removes 1881 unsafe or uncertifiable modifier combinations. |
| Full C01-C14 ledger probes, explicit hand-picked object targets | 22 | 3 | 2 | One loss: C04 `Children are present.` with the multi-token outside event. |
| C02/C05 exact fixture replay, missing/literal observations | 4 | 3 | 3 | Required totals preserved; literal C05 remains review. |

**Over-refusal cost:** The deliberately adversarial corpus loses 2374/3709 baseline authorizations (about 64.0%); this is **not** a production refusal rate. The benign certified grid loses 0/486, and the base-authorizing pre-mortem capability table loses 0/16. Of the 22 full-ledger object probes, C04 loses its former total-1 authorization: `present` is not a certified open modifier, and its outside `playing together rather than posing` sentence cannot be fully certified either. Certifying only `present` would not establish that outside sentence. This is conservative review, not an inferred child count. All other fixture-probe refusals were already refusals.

Legacy authorizing controls using `chipped`, `sleeping`, `smiling`, `news`, `glasses` and `antique` now have explicit refusal tests. Their grammar/identity/length controls use `solid`, `small`, `red`, `glass`, `metal` or `smooth` so they still test the original positive branches. Left/right and sleeping/running ambiguity controls use certified distinct properties; their original words are retained in the new refusal sweep. No old matcher or owner rule was relaxed. Uncertified compounds such as `coffee cup` can still be parsed by `trusted_count`, but cannot autonomously authorize through `_bind_group`.

### Commands and checks

Interpreter for every Python command: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` (Python 3.12.10). Interpreter/pip origins and disabled user site verified; versions: pytest 9.1.1, Hypothesis 6.168.3, Ruff 0.16.7, Flake8 7.3.0, mypy 2.3.1. No installation. `run.py` preserves exact argv, cwd, exit code and elapsed time in one JSON/log pair per command.

Environment: `PYTHONPATH=<tree>/src;<worktree>/.tmp/c2n1/reports`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; TMP/TEMP/TMPDIR `<worktree>/.tmp/c2n1/scratch/tmp`; Hypothesis storage `<scratch>/hypothesis`; mypy cache `<scratch>/mypy`. The origin plugin redirects both the conftest Hypothesis setting and `project_tmp` into scratch. Unique pytest basetemps are `<scratch>/basetemps/<run>`. All pytest invocations are serial, no `-n`, with `-p no:cacheprovider -p origin_plugin -o pythonpath=<tree>/src`.

| Check | Actual command / selection | Result and report |
|---|---|---|
| Ruff | `python -m ruff check src tests scripts --no-cache` | clean, `accepted-ruff.log` |
| Format | `python -m ruff format --check src tests scripts --no-cache` | 388 files already formatted, `accepted-format.log` |
| Flake8 | `python -m flake8 src tests` | clean, `accepted-flake8.log` |
| Mypy as configured | `python -m mypy` | clean, 155 source files, `accepted-mypy.log` |
| Two focused files, **once combined** | `python -m pytest tests/unit/test_missing_object_placement.py tests/unit/test_observation_audit.py -q` plus environment/options above, basetemp `focused-final` | **2248 passed, 17 failed, 41 setup errors**, `focused-final.log`; not relabelled as a clean run |
| Only affected nodes + 21 new legacy rows | Exact 58 original failed/error node IDs in `focused-affected.json` plus `test_c2n1_displaced_legacy_vocabulary` | 55 passed, 24 temp-parent setup errors; `focused-affected.log` |
| Only remaining 24 setup errors | Exact node IDs in `focused-temp-fix.json`, new basetemp | **24 passed**, `focused-temp-fix.log`; all original 58 failures/errors resolved, all 21 new rows passed |
| New properties, final source exploration | `-k c2n1_property --hypothesis-show-statistics`, `N1_EXPLORE=1`, new basetemp | **2 passed**, 3000 examples each; `explore-final.log` |
| Final candidate differential | `python .../reports/refresh.py`, child evaluator with asserted source origin; immutable completed base results reused | **4066 rows, new 0, errors 0**, `differential-final.json` |
| Full fixture controls | `-k 'c2n1_full_fixture or c2n1_previous_open or c2n1_existing_case or c2n1_closed_alphabet'` | **28 passed**; subsequently included in combined run; exact base/candidate fixture replay in differential |
| Copied-tree mutation control | `-k 'c2n1_uncertified_sibling_slots or c2n1_every_modifier'` | **126 passed**, asserted copy source; `mutant-control.log` |
| Diff hygiene | `git diff --check` | clean |

Across the one combined run and targeted repairs, all **2327** final test cases have passing evidence (2248 unchanged passes + 58 repaired + 21 added). This is cumulative coverage, **not** a claim of one clean 2327-test run. After the refusal-precedence-only runtime adjustment, final-source properties and candidate differential were refreshed; base evaluation and unchanged mutant targets were not replayed.

### Targeted copied-tree mutants

`mutate.py` copies the complete non-secret tracked candidate tree, asserts origins through the plugin, runs one pytest at a time, and restores source bytes in `finally`. Each mutation is one changed authorization check; the focused control passes. All kills are intended authorization assertions, not setup failures.

| Mutant | Changed check | Focused test selection | Result |
|---|---|---|---|
| M1 | `all` modifier membership becomes `any` | `c2n1_every_modifier` | killed: 2 assertion failures, 16 passed |
| M2 | Remove predicate membership | `c2n1_uncertified_sibling_slots and predicate` | killed: 12 assertion failures |
| M3 | Remove holder/anchor membership | `c2n1_uncertified_sibling_slots and (holder or anchor)` | killed: 24 assertion failures |
| M4 | Remove counted noun/location membership | `c2n1_uncertified_sibling_slots and count_place` | killed: 12 assertion failures |
| M5 | Ignore target-related outside sentences | `c2n1_uncertified_sibling_slots and outside` | killed: 12 assertion failures |
| M6 | Remove measure-subject membership | `c2n1_uncertified_sibling_slots and measure` | killed: 12 assertion failures |

Exact replacements, source digests, commands and outputs: `mutants.json`, `M1`-`M6` log/JSON files. Later changes moved only target/alphabet and invalid-count refusal precedence; the six mutated expressions are unchanged. M4's exercised count-location rows have a valid trusted count, so that precedence change does not shadow its kill. The combined run confirms all six focused control selections still pass. Historical A1-A6 mutants: `not_run`, targets unchanged.

### Configuration audit and literal classification

Every runtime row below is in `src/image_correction/observation_audit.py`. No configuration schema or example/profile changes: these are authorization invariants, not resource/deployment choices. Non-default override tests are inapplicable; **failure** and capability tests are supplied instead. Existing configuration settings remain subject to their inherited audit.

| Operational value/behavior | Configuration path | Validation | Example/profile | Failure/positive test | Literal class |
|---|---|---|---|---|---|
| Colour class and its 15 exact members | None; safety invariant | All-token membership | None | each-certified-member + vocabulary inventory + uncertified siblings | safety-bound |
| Material class and its 12 exact members | None; safety invariant | Same | None | Same, glass versus glasses exact-token controls | safety-bound |
| Size class and its 10 exact members | None; safety invariant | Same | None | Same; quantity words stay outside existing grammar | safety-bound |
| Shape class and its 8 exact members | None; safety invariant | Same | None | Same; round retains existing refusal | safety-bound |
| Finish class and its 5 exact members | None; safety invariant | Same | None | Same; painted/carved/chipped remain uncertified | safety-bound |
| Integrity class and its 3 exact members | None; safety invariant | Same | None | Same; C02 coherent full ledger | safety-bound |
| Location class and sole member lakeside | None; safety invariant | Same, including measure subject | None | Same; C02 and M6 | safety-bound |
| `placement_modifier_uncertified` enum value | None; reason-code protocol | Existing `PlacementCode`, review outcome filter | None | sibling code assertions and `test_gate_keeps_only_valid_placement_codes_in_the_review_outcome` | protocol-bound |
| Every modifier, including outside-group target text | None; safety invariant | `_bind_group` on planning and reply validation | None | all 68 attacks, nine-slot sweep, both properties, M1-M6 | safety-bound |
| `[:-1]`, optional leading determiner removal, exact membership | None; safety invariant | One grammar-established head; every earlier content token checked; no stemming | None | case/article, multi-modifier, A6/head tests, M1 | safety-bound |
| Tuple field indexes 1/2, parse start 0, None sentinel | Existing internal parser layout | Existing whole-phrase/count/subject contracts | None | count/place/measure controls and unchanged parser tests | protocol-bound |
| Existing owner, alphabet, slot/frame, head-plural, count/measure vocabularies and bounds | Existing paths unchanged | Existing checks retain their semantics; only new refusal gates | Existing profiles unchanged | A5/A6 focused/property evidence; corrected code precedence regressions | Inherited protocol-bound/safety-bound categories |
| Test JSON rows, independent vocabulary, boxes, example limits, 300/3000 settings, random seed, synthetic ledger IDs/observations, report paths | Test-only | Explicitly labelled CPU contract harness | Test-only | Baseline controls, properties, differential and mutants | test-only |

No new configurable literal, hidden material default, ignored setting, platform-specific runtime value, unclassified literal or retained defect is introduced. Model/provider/device/resources/concurrency/inference/deadline/storage/lifecycle settings are unchanged. The test runner's Windows interpreter path is test-only and prescribed by the user, not production logic.

### Self-review, preparation failures and residuals

- Reviewed every runtime diff hunk, caller rebinding, modifier slot, exact-token normalization, all new refusal paths, old A5/A6 semantics, configuration rows and test-oracle changes. The gate only removes authorization; no successful fallback or exception swallowing was added. All relevant external APIs are installed stdlib/pytest/Hypothesis APIs, verified through executed calls and recorded versions; no new runtime dependency or device lifecycle exists.
- Initial new-row precheck: **65 failed, 627 passed**. One real implementation mistake let the measure subject parse include `remains`; fixed by slicing at the already-certified measure copula. Eight round-member controls were invalid because round was already reserved; the member was removed, not enabled. C07's old unsupported `by` relation was corrected to a refusal expectation. The corrected scoped precheck passed **711** tests. The first property shrink exposed the same measure-base issue; no unauthorized counterexample was found.
- First differential driver failed at import because the explicit full-tree test package root was absent from sys.path. Fixed in the driver. The first wider fixture probe used SAT/visible for a NEGATIVE and produced one harness ValidationError; corrected to ABSENT and reran only fixture inputs. Corrected fixture probes have explicit, matching noun targets; discarded mistaken target probes are retained in the initial report and not counted in final results.
- The one combined run exposed the harness `project_tmp` replacement signature mismatch, then the targeted retry exposed a missing parent for pytest's basetemp. Both fixed in the local runner, with only affected nodes rerun. Lesson for PM at acceptance: a temp-redirect plugin must preserve fixture arguments **and** prepare the explicit basetemp parent; exercise a project_tmp and tmp_path consumer before a final combined run.
- Ruff initially found split-list/style/line-length issues; fixed, with final configured checks clean. No production workaround or skip was added for a harness problem.
- Broad English polysemy, unrecognized head-noun identities, synonym/hypernym relationships, the split-place excerpt, and the reviewed-placement product gap remain outside this delta. The allowlist is a conservative bounded capability choice. A naked noun head is not reclassified by this work. This is not GPU, visual, quality or performance acceptance.

### Completion report

- **Work completed:** shared N1 authorization gate and precise diagnostic; tracked 68/18 tables; 54-member nine-slot controls; hostile rebind tests; independent properties; exact full-fixture replay; differential, six mutants and static checks. Four intended Git changes: runtime, placement tests, test data and this task record. Central docs deferred under decision 113.
- **Result and evidence:** all checks described above, including the original failed combined run and targeted repairs. Final-source properties/differential pass. Configuration impact is None for the stated reason; every changed literal/value is classified. No commit/push.
- **Important decisions:** strict token membership, no new stemming; conservative modifier classes; preserve A5/A6 parsers and refusal precedence; inspect target-related outside text; report C05's literal unverifiable observation honestly; record every corpus removal.
- **Problems/risks/remaining work:** independent high-risk review and PM acceptance; finite corpus is not language completeness. C04 and broader uncertified vocabulary lose autonomy. No new live evidence.

### Handoff

- **Current status:** REVIEWING; candidate ready for independent delta review, **not release acceptance**. Branch `c2n1-20261003`, HEAD/base `e5d7119`; no commit or push.
- **What was already done:** N1 class fix, tracked catalogue/member/legacy tests, all required CPU gates with transparent targeted repairs, exact fixture comparison, configuration audit and source review. Final manifest verification is authoritative for frozen bytes.
- **What the next agent must do:** Verify the frozen manifest first; independently review the allowlist and outside-text narrowing, sample the six mutant kills and every removal class, and decide acceptance. PM owns central documentation/status/snapshot/lessons, integration, CI and the later authorized GPU batch.
- **What must not be repeated:** Do not rerun unchanged full focused files or historical mutants; do not claim the initial combined run was clean or C05 literal observations authorized; do not reopen rejected words by adding denylists or stemming; no secrets/GPU/network/providers/Gemini/installs/commit/push in this assignment.

### not_run

Full repository suite, CI, Linux execution, GPU/cloud/provider/Gemini/Qwen/SAM/editor inference, visual quality, performance and final integration review: **not_run**, outside scope or prohibited. Installs, commit and push: **not_run**, prohibited. Central acceptance documents: **not_run**, PM-owned under decision 113. All existing `.secrets` content remained unopened.

### Cleanup and final integrity

Cleanup inventory and freeze/verification results are appended below after owned processes exit. The manifest will include the four changed files, pre-mortem input and cited stable reports, and exclude itself, scratch and the post-freeze verifier output. Nothing in the manifest will be changed after freezing.
Cleanup completed after all owned child runs exited: **1,863 files / 214 directories / 218,996,824 bytes reclaimed** (about 208.9 MiB). The exact resolved scratch path was checked inside this worktree; a no-follow inventory found **0 links/junctions** before deletion. `cleanup.json` confirms `exists_after: false`. No scratch remains; the inherited pre-mortem and small command logs, corpus/results and replay scripts remain under `.tmp/c2n1/reports/` for review. No service or worker was started; subprocess runs were awaited to completion.

Final freeze: `python .tmp/c2n1/reports/freeze.py` with the canonical interpreter and disabled user site/bytecode. Then the required command:

`D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\pm-scripts\verify_any.py D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\c2n1-20261003 .tmp/c2n1/reports/candidate-manifest.json`

`verify.log` contains the actual result; this pre-freeze task text does not fabricate it. The frozen manifest is `{base, branch, entries: {path: sha256}}` and contains no scratch, credential or model file. No frozen candidate byte is changed afterward. Git status is the four intended source/test/task/data changes, with no commit/push.
# Attempt 8 (tier 4, Astra 3): head-independent modifiers

## Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name:** C2R-N1 Attempt 8, last implementation attempt; review round 2 remains PM-owned.
- **Responsible role:** Codex implementer, user-assigned GPT-6 Astra, tier 4, chain attempt 3 of 3. No delegated reviewer or model is started.
- **Reasoning effort and reason:** high-risk authorization semantic audit; no independently observable effort setting is claimed.
- **Skills:** configuration impact was completed from AGENT_TASK_TEMPLATE.md before runtime editing. The repository-local `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md` were located/read during completion and applied to the audit/handoff; they were not preloaded.
- **Objective:** certify only head-independent modifiers, close Sol F1 without noun exceptions, preserve C02/C05/N4 and A5/A6.
- **Current status:** REVIEWING; predecessor Attempt 7 is not accepted (Sol F1). Attempt 8 CPU/source gates pass; final round-2 review and PM acceptance remain pending.
- **What was already done:** read round-1 findings, runtime vocabulary and binding helper, tracked tests and predecessor evidence; preserve all historical reports.
- **Scope and affected files:** observation_audit.py, placement tests and fixture table, this task, local reports. Central acceptance records remain PM-owned under decision 113.
- **Expected output:** conservative candidate, tracked sibling/head properties, same-corpus differential plus new sweep, 3-6 copied-tree mutants, one clean serial focused run and static checks, frozen manifest.
- **Acceptance criteria:** all eight user gates; no new authorization; required full-ledger totals; every retained member justified.
- **Constraints and security cautions:** canonical read-only venv, worktree source, disabled user site/bytecode; all temporary storage in .tmp/c2n1/scratch; no secrets, network, GPU, providers, Gemini, installs, commit or push; sequential pytest only.
- **What must not be repeated:** do not weaken A5/A6 or add noun exceptions; do not rewrite prior evidence or call vocabulary membership a semantic proof.

### Configuration impact

None: the delta narrows a fixed authorization invariant in src/image_correction/observation_audit.py. No service/backend or model/provider/path/device/resource/concurrency/inference/timeout/lifecycle configuration changes, no schema or profile changes, and no external API is introduced. The remaining vocabulary is safety-bound, not a user/deployment choice. Test fixtures, corpus limits and runner paths are test-only. Existing schemas and profiles remain unchanged; override tests do not apply to unchanged settings.

### Implementation plan

1. Review every class against the stronger invariant. Coherent describes consistency, connectedness or phase alignment of its head; none substitutes a representation or adds/removes referents. Lakeside describes location; intact affirms integrity. C02 therefore does not hit the stop condition.
2. Conservatively shrink certification to coherent, intact and lakeside. Remove all material words, and do not retain entire broad colour, size, shape or finish classes on a single safe-sense argument. This deliberately exceeds the minimum reproduced material/flat fix; unknown or unproved senses review. No noun-specific exception or configurable bypass.
3. Retain Attempt 7 attack/property/differential infrastructure. Preserve original positive corpus inputs as capability-loss evidence; where old grammar tests need an authorizing modifier, use a certified token and separately track the original refusal. Add the exact Sol 14 rows plus a mixed animate/body-part/artifact sibling grid and an exhaustive finite head-independence property with positive baselines.
4. Compare exactly the prior 4066 inputs with both historical Attempt 7 and current outcomes against e5d7119; evaluate new rows against copied e5d7119. Assert package/module origins in every Python child.
5. Run the two focused files serially in one invocation, then changed-line copied-tree mutants and lint/types. Record failures honestly, review the complete diff, clean scratch without following links, freeze last and run verify_any.py.


### Semantic review and final allowlist

Sol F1 is fixed by removing certification, not by choosing safe nouns or adding exceptions. The stronger invariant is a semantic review obligation before admission: a token must preserve the existence, number and real-versus-representation/substitute kind of its referent across heads. Exact token membership then enforces that decision in all existing slots. A passing word/head grid alone cannot certify an English sense.

| Class | Attempt 7 | Attempt 8 |
|---|---|---|
| colour | 15: `black`, `blue`, `brown`, `gold`, `gray`, `green`, `grey`, `navy`, `orange`, `pink`, `purple`, `red`, `silver`, `white`, `yellow` | none; class removed |
| material | 12: `brick`, `ceramic`, `cotton`, `glass`, `leather`, `metal`, `metallic`, `plastic`, `silk`, `stone`, `wood`, `wooden` | none; class removed |
| size | 10: `huge`, `large`, `narrow`, `short`, `small`, `tall`, `thick`, `thin`, `tiny`, `wide` | none; class removed |
| shape | 8: `circular`, `curved`, `flat`, `oval`, `peaked`, `rectangular`, `square`, `triangular` | none; class removed |
| finish | 5: `glossy`, `matte`, `polished`, `rough`, `smooth` | none; class removed |
| integrity | 3: `coherent`, `intact`, `solid` | `coherent`, `intact` |
| location | 1: `lakeside` | `lakeside` |

**54 -> 3 spellings; 51 removed.** Every old member was revisited. Only the following three receive certification; no implicit class expansion, stemming or synonyms are admitted.

| Retained member | Head-independent justification |
|---|---|
| `coherent` | Consistency, structural connectedness or phase alignment describes the same referent; none of these readings replaces it with a model, depiction or substitute, removes it, or establishes a different number of referents. |
| `intact` | Affirmation that the referent retains its integrity presupposes that same referent; it does not introduce missing parts, representations, substitute materials or cardinality. |
| `lakeside` | Spatial adjacency to a lake locates the referent without replacing, removing or multiplying it; when the head already denotes a picture/model, that kind comes from the head, not the location modifier. |

**C02 stop-condition decision:** `coherent` is justified above and is retained explicitly. It is not certified merely because C02 needs it. The full C02 ledger still authorizes total **1**, including its `lakeside` measure subject. If round-2 review defeats this justification, C02 must go to review and the PM must decide; do not add a C02 exception. C05 synthetic missing full-ledger replay retains **3**; C05's literal `unverifiable` event still reviews. N4 retains **2**. These are labelled CPU contract/replay results, not inferred Qwen or editor reachability.

Disposition of the other classes is deliberately more conservative than the seven reproduced phrases. Material certification is removed entirely, including all 12 admitted material spellings and every unlisted material. Gold/silver and the already excluded golden can denote substance. Flat has the reproduced deflation reading. Miniature/mini/model/scale forms can select a representation. Carved can select a represented figure; standard has an unresolved normative identity. Solid can mean substance/fill rather than an invariant structural property, so it is no longer certified. Colour compounds also have head-sensitive readings (for example black eye, purple heart or pink elephant); single safe hue readings do not certify the class. Short/thin can select shortage/absence readings; shape and finish descriptions can select a form or unfinished rendering in context. The remaining individual size/shape/finish/colour words were **not proven unsafe on every head**; they are removed because this last-attempt candidate does not certify their universal head independence. This is an explicit capability reduction, not fabricated semantic counterexamples for every removed word.

No additional location word is admitted. Existing `left`/`right` and other unknown location words remain refusals. `golden`, `miniature`, `carved` and `standard` were absent in Attempt 7 and remain absent. Gemini's optional diagnostic change is **not_run**: outside non-group relations still fail closed with the existing code. No runtime function, A5/A6 constant or grammar production changed in Attempt 8; AST comparison reports only `_PLACEMENT_MODIFIER_CLASSES` changed.

### Tracked tests, properties and capability cost

- The original **68 attacks and 18 capability inputs** remain verbatim. Their historical expected totals remain in the fixture; `attempt8_capability_totals` separately records the narrowed current outcomes. Four of the 16 previously authorizing pre-mortem capability rows still authorize; 12 now review. These C01-C18 pre-mortem IDs are not the Sprint 4 fixture IDs.
- `head_dependent_refusals`: **1,218 tracked rows**, comprising Sol's exact seven phrases with both head-only and full-phrase targets (**14**) plus **1,204 siblings**: 43 modifiers x 14 heads x 2 target forms. Families cover materials, colour-as-material, size-as-model and other uncertified forms. Heads include lion/horse/cat/bird/flower/rose, eye/hand/leg/tooth, and tire/chair/cup/statue. Every row checks planning and hostile reply rebinding through six real composition stages and requires `MODIFIER_UNCERTIFIED`.
- `test_c2n1_removed_member_refuses_every_slot`: **51 x 9 = 459** rows, including both members with proven unsafe readings and precautionary capability removals. All refuse with the exact diagnostic.
- `test_c2n1_head_independence_exhaustive`: **3 x 9 x 9 = 243** positive combinations. The actual modified head changes in holder, anchor, count-location and measure slots as well as nominal/target/predicate/count/outside slots. Each head kind has the same positive total, never a vacuous all-refusal result.
- `test_c2n1_property_head_independence`: **108 passing, 0 failing, 0 invalid**, exhausts 3 words x 9 slots x 2 cases x 2 articles; each draw checks all nine mixed heads (**972 head evaluations**). Count-location's context article stays `a` to keep its exact ledger excerpt distinct from the count phrase. This restriction avoids overlapping source spans; it does not bypass authorization or filter by the runtime outcome.
- Existing Attempt 7 independent-token and insertion properties remain: **300 passing each** (insertion has 50 invalid draws from its explicit `assume`, not counted as passes). The insertion baseline is now coherent. The other existing A5/A6 properties remain active. Positive grammar controls use admitted words; the F1 predicate and modifier pools stay disjoint so near-miss tests reach their original branches.
- Original F1/H review tables remain unchanged. Seventeen F1 rows now refuse earlier with the modifier code; **34 additional tests** (17 planning and 17 hostile rebind variants) use independently specified coherent/intact/lakeside substitutions and still require `TARGET_AMBIGUOUS`. This preserves A5 identity-gate evidence rather than letting new modifier refusals hide it. Grammar-control before/after text is recorded in `a8-grammar-control-changes.json`; the final task/test diff and later F1 adjustments are authoritative.

### Differential against e5d7119

| Corpus | Rows | Base authorizes | Attempt 7 authorizes | Attempt 8 authorizes | Removals from base | New authorization / changed authorized total / errors |
|---|---:|---:|---:|---:|---:|---|
| Unchanged Attempt 7 corpus | 4066 | 3709 | 1335 | 67 | 3642 | 0 / 0 / 0 |
| New semantic refusal + mixed-head grid | 1461 | 1461 | not_run | 243 | 1218 | 0 / 0 / 0 |
| Combined evaluated rows | 5527 | 5170 | not applicable | 310 | 4860 | 0 / 0 / 0 |

On exactly the same 4066 inputs, removals rise from **2374 to 3642: +1268**. There are also zero new authorizations relative to Attempt 7. The stronger allowlist retains 27/486 of the old certified-word grid (three words x nine slots); this large over-refusal is deliberate and must be accepted by PM. These adversarial corpus rates are not production rates. Every removal is enumerated with its input and before/after outcome in `a8-removals.json`; summary, fixture results and hashes are in `a8-differential.json`.

Historical base/candidate result files and the unchanged input corpus were hash-checked against the preserved Attempt 7 manifest before reuse. Supplemental baseline runtime is the complete non-secret tracked tree materialized with `git show e5d7119:<path>`; `a8-base-tree.json` records all 844 hashes. Its evaluator uses the preserved Attempt 7 test driver because the new decorators refer to an enum absent from main. `_n1_run`, make_ledger, verdicts, approved, _pair_reply, _c2r_boxes and validate_plan are AST-identical between drivers; all runtime/config bytes stay baseline bytes. Both base and candidate evaluator imports are asserted. No baseline error is classified as refusal or excluded from the final passing corpus.

### Commands and checks

Canonical executable throughout: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`. `a8.ps1` sets PYTHONPATH to worktree src plus the report plugin, PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, TMP/TEMP/TMPDIR to `.tmp/c2n1/scratch/tmp`, HYPOTHESIS_STORAGE_DIRECTORY to scratch/hypothesis and MYPY_CACHE_DIR to scratch/mypy. The pytest `pythonpath` override and plugin assert the actual source root, including copied trees; the plugin restores Hypothesis storage after conftest and redirects project_tmp with its original fixture signature. All pytest basetemps are distinct and created under scratch. No `-n`; one pytest process at a time.

Environment verified live: Python **3.12.10**, canonical pip **25.0.1**, user site false, pytest **9.1.1**, Hypothesis **6.168.3**, Ruff **0.16.7**, flake8 **7.3.0**, mypy **2.3.1**. No dependency installation or new runtime external API.

| Check | Actual command (canonical Python unless noted) | Result / report |
|---|---|---|
| Focused final, serial combined | `-m pytest tests/unit/test_missing_object_placement.py tests/unit/test_observation_audit.py -q -p no:cacheprovider -p origin_plugin -o pythonpath=<worktree>/src --basetemp=<scratch>/basetemps/a8-focused-final --hypothesis-show-statistics` | **3607 passed**, 0 failures/errors/skips; `a8-focused-final.log/json` (3590 placement + 17 observation) |
| Same-corpus differential | `a8_validate.py differential`, evaluate.py with fixed prior inputs; corrected supplemental stage `a8_validate.py finish` | 5527 rows, no new authorization, no errors; `a8-differential.json` |
| Copied-tree mutants | `a8_validate.py mutations`; exact sequential pytest commands in per-run JSON | control 459 passed; 4/4 killed, 9 intended assertion failures each |
| Ruff | `-m ruff check src tests scripts --no-cache` | clean, `a8-ruff.log` |
| Format | `-m ruff format --check src tests scripts --no-cache` | 388 files formatted, `a8-format.log` |
| Flake8 | `-m flake8 src tests` | clean, `a8-flake8.log` |
| Types | `-m mypy` | clean, 155 configured source files, `a8-mypy.log` |
| Structural self-review | `a8_review.py` | all runtime functions/A5/A6 unchanged; catalogue inputs intact; configs unchanged; rules byte-identical; `a8-self-review.json` |
| Diff hygiene | `git diff --check` | clean; normal CRLF normalization warning is not a whitespace defect |

The only test-file change after the clean combined run was ordering the stdlib math/re imports for Ruff; no test statement, input, assertion or runtime byte changed. No redundant full suite was run for import sorting. The subsequent copied-tree control/mutants imported the final sorted file. The runtime SHA-256 throughout final differential/tests/mutants is `cb6e84f64eaf0f8801c688e34ae27ec8d86f502a3065fdd5970a25ee5a6864ba`.

### Changed-line copied-tree mutants

Each mutant adds one removed member to the changed `integrity` frozenset literal; it must not recover authorization merely by being re-certified. Every copied source is restored in finally, with byte equality asserted. Baseline control: 459 passes. Selection for each mutant: `test_c2n1_removed_member_refuses_every_slot and <word>`; all nine slots fail their refusal assertion with `authorized=True`, not setup/collection failures.

| Mutant | Class represented | Result |
|---|---|---|
| add `stone` | material representation | killed, 9 assertion failures |
| add `gold` | colour-as-material | killed, 9 assertion failures |
| add `flat` | head-dependent privation | killed, 9 assertion failures |
| add `solid` | rejected integrity/substance ambiguity | killed, 9 assertion failures |

Exact mutations, source hashes, commands and logs: `a8_validate.py`, `a8-mutants.json`, `a8-mutant-{stone,gold,flat,solid}.{json,log}`. Historical A5/A6/Attempt 7 mutants are **not_run** because their function targets are unchanged.

### Configuration audit and literal classification

No deployer setting is changed: configuration paths/examples/profiles and non-default override tests are **not applicable** for the concrete Configuration impact reason above. Failure tests enforce the changed safety choices. This table supersedes Attempt 7's lexical safety claims; its unchanged protocol/grammar audit rows remain applicable.

| Operational value / behavior | Configuration path | Validation | Example/profile | Failure or positive test | Retained-literal class |
|---|---|---|---|---|---|
| `integrity` class label | none, fixed authorization grouping | immutable map; independent exact inventory | none | test_c2n1_vocabulary_inventory | safety-bound |
| `coherent` | none, fixed safety vocabulary | exact all-token checks in planning and rebinding | none | full C02 ledger; member + exhaustive/property head grids | safety-bound |
| `intact` | same | same | none | member + exhaustive/property head grids | safety-bound |
| `location` class label | none, fixed authorization grouping | immutable map; exact inventory | none | inventory and measure-slot controls | safety-bound |
| `lakeside` | none, fixed safety vocabulary | every modifier slot, including measure | none | full C02 ledger; head grids | safety-bound |
| 15 colour spellings removed; empty colour certification | no override permitted | absence from exact vocabulary | none | 15 x 9 removed-member rows; colour-as-material sweep | safety-bound narrowing; no colour literal retained in runtime |
| Entire material class: 12 old spellings removed | no override permitted | all unknown material words refuse | none | 12 x 9 rows; Sol 14; material/head sweep; stone mutant | safety-bound narrowing; prior material-certification defect removed |
| 10 size spellings removed | no override permitted | no admitted size class | none | 10 x 9 rows; size-as-model sweep | safety-bound narrowing |
| 8 shape spellings removed | no override permitted | no admitted shape class | none | 8 x 9 rows; flat tire; flat mutant | safety-bound narrowing; flat-certification defect removed |
| 5 finish spellings removed | no override permitted | no admitted finish class | none | 5 x 9 rows; carved remains uncertified | safety-bound narrowing |
| `solid` removed from integrity | no override permitted | exact member absence | none | 9 removed-member rows; sibling grid; solid mutant | safety-bound narrowing |
| Existing all-token/optional determiner/head-slot checks, whole-parse gates and diagnostic | unchanged since Attempt 7 | same _bind_group in planning/rebinding; AST equality | unchanged profiles | focused A5/A6/N1 tests and prior audit | existing safety-bound / protocol-bound as separately itemized in Attempt 7 |
| 14 exact review inputs + 1204 sibling inputs, independent expected lists, F1 substitutions/code expectations, head classes, article/case choices | test-only | six-stage tests and positive baselines | test-only fixture JSON | clean combined run; 4 mutants | test-only |
| 3/9/108/300 domain sizes, expected totals 1/2/3, report paths, canonical Windows interpreter, mutant words and runner arguments | test-only | generated-domain exhaustion, unchanged policy/geometry controls, asserted origins and local containment | test-only reports | focused/property/differential/mutant commands | test-only |

There is no new configurable, artifact-bound or protocol-bound literal in the Attempt 8 runtime delta, no hidden default or ignored setting, and no retained literal classified as defect. Model family/variant/task/format, provider/endpoints/artifacts, devices/dtype/RAM/VRAM, workers/concurrency/batches, geometry/inference/seed, retries/deadlines, storage and lifecycle remain byte-unchanged. All 51 removed members are individually named in the class table and independent refusal fixture.

### Self-review, failed preparation runs and lessons

- Source review covered the exact Attempt 8 diff, every retained token/sense, all nine modifier positions, unknown-word refusal, hostile validation/reconciliation, A5/A6 identity/count/ownership rules, full fixture obligations, configuration/literals, security, platform and lifecycle. The sole runtime AST change is the vocabulary declaration. No new I/O, exception fallback, concurrency path, resource owner or secret handling exists. Profiles and AGENTS.md/CLAUDE.md are unchanged, with the latter byte-identical.
- Initial N1 precheck: **1983 passed, 13 failed**. Three expected capability losses (tall/circular/peaked) were omitted from the new expectation map; nine positive grids plus the property used cup as both placed and holder/anchor/measure head, correctly hitting an existing identity refusal. The grid now uses a disjoint lamp as the placed object for those slots. All 1218 refusal rows already passed.
- First combined preparation: **3536 passed, 37 failed**. Thirty-four were stale F1 diagnostic assertions (17 original rows in two paths), two were table-presence assertions accidentally changed while their historic tables were preserved, and one was the article-generated overlapping ledger excerpt. The original rows are preserved, earlier refusal codes asserted explicitly, and 34 safe variants recover identity-branch coverage; the text-inventory assertions are restored and the excerpt generator corrected. No runtime rule changed to satisfy these failures.
- The next invocation stopped at collection with a missing `re` import in the new test renderer; no tests ran. The import was added. The final combined invocation is the clean **3607-pass** evidence, not cumulative repair accounting. Ruff then required only stdlib import ordering.
- The first supplemental baseline evaluator stopped at import because new decorator parameters used `PlacementCode.MODIFIER_UNCERTIFIED`, absent on e5d7119. It produced no semantic baseline rows. The preserved predecessor driver, with all seven composition helpers verified AST-identical, resolves the harness mismatch without patching main. Corrected final corpus has zero errors. Prior-corpus evaluation was reused, not rerun.
- **Lesson for PM acceptance:** when narrowing a vocabulary, preserve historical refusal data and update diagnostic precedence explicitly; pair it with certified controls that reach the old authorization branch. Generator heads must be disjoint from fixed placed heads, and source excerpts must remain nonoverlapping. Run import/static checks before spending a full combined run. These repeated harness mistakes are implementation preparation failures, not flakiness or review findings to conceal. PM adds the concise lesson to LESSONS_LEARNED.md once at acceptance under decision 113.

### Completion report

- **Work completed:** vocabulary shrunk 54 -> 3 in observation_audit.py; original attack inputs preserved; 1218 semantic refusal rows, 459 all-slot removal checks, exhaustive/generated head properties, F1 identity controls and explicit capability losses tracked; exact old/new differential, four mutants, focused and static checks complete.
- **Result and evidence:** CPU/unit/mock_contract and synthetic replay only; clean combined 3607 tests; 5527 differential rows, zero new authorization; four intended kills; all lint/types pass. Full commands, failed runs, counts, source origins and hashes are retained under `.tmp/c2n1/reports/a8-*`.
- **Important changes and reasons:** precautionary whole-class removal avoids another noun-specific exception chain; C02's required words have explicit semantic justifications. No context-specific safe-sense inference. Over-refusal increased substantially and is visible to PM.
- **Problems, risks and remaining work:** final independent round-2 review, PM acceptance and integration. Finite grids test implementation invariance, not every English sense; review must assess the three lexical justifications. User decision 136(a) applies if a wrong-authorization class survives final review; this implementer neither declares that review passed nor silently changes profiles.

### Handoff

- **Current status:** REVIEWING; candidate ready for last round-2 CPU/source review, not release acceptance. Branch `c2n1-20261003`, HEAD/base `e5d7119ff68585a58e4701b4fe49087bf530df6b`, uncommitted; no push.
- **What was already done:** fixed the triaged class conservatively, preserved C02/C05/N4 and A5/A6, completed the tests/differential/audit/self-review and honest failed-run record. Candidate manifest and cleanup evidence below bind the final handoff.
- **What the next agent must do:** verify manifest first; review only the last delta and its semantic certification/removal cost, sample mutant assertions and unchanged-input differential; return the decision to PM. If wrong authorization remains, apply the user's decision 136(a), not another repair loop. PM owns central docs/status/context/lessons once accepted.
- **What must not be repeated:** do not repeat unchanged full tests or historical mutants; do not re-certify a broad class using a safe example head; do not edit failed evidence or imply literal C05/Qwen/GPU/quality acceptance. Do not start another model/review chain from this lane.

### not_run

Final independent round-2 review, PM integration, central acceptance documents, full repository suite, CI, Linux execution, GPU/Qwen/SAM/editor inference, provider/cloud/Gemini calls, visual/quality/performance tests: **not_run**, outside scope or explicitly prohibited. Historical unchanged mutants and optional diagnostic change: **not_run**, no authorization benefit. Installs, commit and push: **not_run**, prohibited. No secrets were opened, searched, copied, hashed or staged.

### Cleanup and freeze

All runner children exited synchronously; all tool exec sessions returned completed. No service, worker or server was started. Cleanup and freeze results are recorded below only after the actions occur. The final manifest is frozen after all candidate/report edits and excludes itself, scratch and the post-freeze verifier output. The preserved Attempt 7 manifest remains a historical binding, not the current candidate manifest.

Cleanup completed: **220,143,623 bytes reclaimed**, **1,885 files / 262 directories**, **0 links or junctions**; scratch no longer exists. `a8-cleanup.json` records the resolved owned path and result. Cleanup inventoried without following links, verified containment before deletion, then removed files/directories bottom-up. Historical evidence, current cited reports and review inputs remain; no unrelated tree, actual model, environment, secret, run evidence or ledger was removed. All started processes are complete.

Final freeze command (after this task edit): canonical Python `.tmp/c2n1/reports/a8_freeze.py`. Required verification command:

`D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\pm-scripts\verify_any.py D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\c2n1-20261003 .tmp/c2n1/reports/candidate-manifest.json`

The post-freeze outputs `a8-freeze.log` and `a8-verify.log` hold the actual results and are intentionally outside the manifest. This pre-freeze text does not assert a verifier result before it occurs. No frozen byte is edited afterward. Final Git scope: modified observation_audit.py, placement tests and task; new c2n1_modifiers.json; branch/base unchanged and no commit/push. Independent review remains **not_run**, PM-owned.

## N1 acceptance

The PM accepts Attempt 8 under decision 137 after READY round-2 reviews from Sol 6.1 and Gemini, pending the single final Opus review. **N1-residual is closed by Attempt 8:** every open modifier in all nine positions requires head-independent certification, and only `coherent`, `intact`, `lakeside` remain admitted. All other modifiers review; bare nouns are unchanged when no other requirement mentions the target; an outside requirement that shares a word with the target (for example `a cat bowl`, `a dog next to the cat` or `the tail of the cat is long` beside `a cat`) now goes to review. Attempt 7's 54-member perceptual allowlist failed Sol's P2 head-dependent class (`stone lion`, `plastic flower`, `glass eye`); noun exceptions and a large perceptual allowlist are rejected.

**Accepted capability cost:** adjectives outside the three retained members go to review. The independent reviewer differential has 6,235 comparable rows, 6,234 base authorizations, 550 candidate authorizations and **5,684 removals**, with **0 new authorizations** and no changed shared authorized total. This is an adversarial reviewer corpus, not a production rate; it is distinct from the author's 4,860 removals across 5,527 rows. Both differentials preserve the narrowing-only result. C02, synthetic-MISSING C05 and N4 retain totals **1, 3 and 2**; literal-UNVERIFIABLE C05 still reviews. The recorded focused suite has **3,607 passed**; no runtime tests were rerun for these docs.

**Residual product work (decision 137b):** modifier-bearing missing objects now always need human review under production `review_required`. F4 will execute approved ones; implementation remains pending. This closes the N1 wrong-authorization class, not the reviewed-execution product gap. Final Opus review, integration and release remain PM-owned.

**Final Opus 5.5 integration review: READY**, no P0-P2 findings. Its two P3 notes:
- **W1:** the bare-noun wording. The PM qualified it at integration in all four documents.
- **W2:** ungrammatical test text such as `a intact table`. This is cosmetic and left as is.

**Pre-existing residual, not caused by N1:** an outside sentence that refers to the target only by a pronoun or a broader word (`it is fake`, `the animal is a toy` beside `a cat`) still passes `_bind_group`, on base and on the candidate. In the full pipeline the observation step normally sends such a case to review. This is recorded alongside the existing pronoun and hypernym residuals.

### Documentation completion report

- **Work completed:** Updated architecture, prompt registry, implementation notes, this acceptance record, lessons and the implementation-plan acceptance line once under decision 113. Runtime code, tests, configuration, STATUS.md and PROJECT_CONTEXT.md were not edited by this documentation task.
- **Result and evidence:** Source/document self-review checks the three exact members, all nine slots, bare nouns, semantic invariant, capability accounting and pending F4/Opus boundaries. Re-freeze uses the existing `a8_freeze.py`, extended to include these documents; the required `verify_any.py` command checks the resulting manifest. Its actual output is the authority for entry count and `bad 0`.
- **Configuration impact:** None: documentation records existing behavior; no service/backend, schema, deployment setting, profile, material default or runtime literal changes.

| Documentation value recorded | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Existing three-member certification and all-slot gate | None; existing safety invariant | Source comparison with `_PLACEMENT_MODIFIER_CLASSES`; Attempt 8 audit unchanged | None; profiles unchanged | Reused Attempt 8 inventory, all-slot, head-independence, refusal and mutant evidence | safety-bound |
| Historical counts, totals and acceptance decisions | None; evidence only | Attempt 7/8 and round-2 review comparison | None | Documentation consistency and manifest verification; runtime replay not_run | test-only |

- **not_run:** Runtime test replay, full suite, CI, live/CPU-live/GPU/cloud inference, network, installs, quality/performance acceptance, final Opus review, integration, commit and push; documentation-only scope or prohibited. No scratch artifacts are required; preserved reports are evidence, not disposable scratch.

### Documentation handoff

- **Current status:** REVIEWING; N1 accepted pending the single final Opus review, documentation updated and candidate to be re-frozen for that review.
- **What was already done:** Recorded head-independent certification, the 5,684-removal reviewer capability cost, reused CPU evidence, decision 137b and the unchanged configuration audit; updated only the requested documentation and freeze coverage.
- **What the next agent must do:** Verify the re-frozen manifest, complete the single final Opus review, then let PM own integration, STATUS.md/PROJECT_CONTEXT.md and F4 reviewed execution.
- **What must not be repeated:** No runtime/test edits, noun exceptions, broad perceptual re-certification, unchanged test/mutant replays, new review chain, historical evidence rebinding or live/GPU claims.
