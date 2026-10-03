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

**None.** No setting, schema, profile or example changes.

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

(Implementer: record Attempt 1 here — the changes, the checks table, the mutants, the audit table, not_run items and the four handoff labels.)
