> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CAPINV-FIX task

Branch `r3-capinv-fix-20261010` from INT `c17ac5e`. Developer: Sonnet 5.5, effort medium.

## Cause
`tests/unit/test_json_depth.py::test_closed_capability_inventory` failed because `tests/fixtures/r3_depth_inventory.json` was stale (219 rows vs 226 actual). The code does not violate the depth contract.
- 9 new parser call sites from merged features, all already guarded (`bounded: true`, explicit `max_depth`):
  - `automatic_review.read_ranking`
  - `candidate_coordinator._stored_scope_facts`
  - `candidate_coordinator._candidate_integrity`
  - `correction_review_operator.register_automatic_plan`
  - `dino_identity_client._read_error_code`
  - `dino_identity_client._parse_vectors` (these two use `MAX_REQUEST_JSON_DEPTH`)
  - `prompt_enhancement.original_ledger_refusal`
  - `prompt_enhancement._calls`
  - `prompt_enhancement._candidate_ledger`
- 2 stale rows: `prompt_enhancement` functions `preserved_prompt` and `enhance` were renamed or split. The `loads_bounded` row of `enhance` moved to `_candidate_ledger`.

## Fix
Inventory only, no runtime change. The 9 new rows are class `BOUNDED`. They reuse the existing reason when the same call was already listed, else the generic "Same-object bounded entry point..." reason. The 2 stale rows are replaced. No existing row was altered. The file keeps LF line endings.

## Sweep
Diffed the full actual inventory (226) against the fixture (219) in both directions. Every row not in the fixture is guarded. No new unbounded entry (`json.loads`, `yaml.safe_load`, FastAPI body) appeared. 0 sibling gaps.

## Configuration audit
No runtime, setting or literal changed. Configuration impact: None (test fixture only).

## Checks
See the results appended below.

- `tests/unit/test_json_depth.py`: 148 passed, 1 warning (anyio typing), run with `-n 2` through the slot limiter. The target test failed before the fix.
- `ruff format --check tests/fixtures`: "5 files already formatted". No Python file changed, so ruff lint and mypy are `not_run` (nothing to check).
- Tests of other modules: `not_run`, no module changed.
- Full suite: `not_run` (the CI run owns it).
