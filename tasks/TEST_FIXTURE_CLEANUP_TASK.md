# Test fixture cleanup (2026-10-07)

- **Problem:** `tests/conftest.py` `project_tmp` and `tests/registry_authority_fixtures.py` `review_registry` created directories under `.tmp/tests/` and never removed them; 23,204 directories (about 5.5 GB) accumulated.
- **Implementer:** Gemini 3.8 Flash high via agy-runner (tier 1, easy/medium, not high-risk), attempts 1-2 (attempt 1 had an order-dependent xdist failure). PM applied the result, fixed ruff/flake8 findings (import order, `contextlib.suppress`, line length) and committed `9976786`.
- **Change:** `project_tmp` and `review_registry` register their directory for teardown cleanup on pass and failure; cleanup refuses paths outside `.tmp/tests`, never follows links or junctions, and restores write permission before deleting read-only files. `review_registry` returns a tuple subclass that also supports `with` and `.close()`.
- **Checks:** `tests/unit/test_fixture_cleanup.py` (7 tests) plus `tests/unit/test_reviewed_placement.py`: 38 passed with `-n 2` (PM rerun); no directory left in `.tmp/tests` afterwards; ruff, ruff format and flake8 clean (mypy covers `src/` only). Gemini also ran test_paths, test_local_first_model_paths, test_wp10_requalification_script and test_visual_composition -k test_qa4 (all passed).
- **Configuration impact:** none (test-only code; `.tmp/tests` is the existing test-only location).
- **not_run:** full suite (CI is the canonical full suite); mutants (review samples them); symlink cases needing elevation (junction cases ran).
- **Next:** one fresh cross-family review (Sol 6.1).
