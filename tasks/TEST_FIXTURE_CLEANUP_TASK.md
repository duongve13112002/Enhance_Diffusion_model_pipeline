# Test fixture cleanup (2026-10-07)

- **Problem:** `tests/conftest.py` `project_tmp` and `tests/registry_authority_fixtures.py` `review_registry` created directories under `.tmp/tests/` and never removed them; 23,204 directories (about 5.5 GB) accumulated.
- **Implementer:** Gemini 3.8 Flash high via agy-runner (tier 1, easy/medium, not high-risk), attempts 1-2 (attempt 1 had an order-dependent xdist failure). PM applied the result, fixed ruff/flake8 findings (import order, `contextlib.suppress`, line length) and committed `9976786`.
- **Change:** `project_tmp` and `review_registry` register their directory for teardown cleanup on pass and failure; cleanup refuses paths outside `.tmp/tests`, never follows links or junctions, and restores write permission before deleting read-only files. `review_registry` returns a tuple subclass that also supports `with` and `.close()`.
- **Checks:** `tests/unit/test_fixture_cleanup.py` (7 tests) plus `tests/unit/test_reviewed_placement.py`: 38 passed with `-n 2` (PM rerun); no directory left in `.tmp/tests` afterwards; ruff, ruff format and flake8 clean (mypy covers `src/` only). Gemini also ran test_paths, test_local_first_model_paths, test_wp10_requalification_script and test_visual_composition -k test_qa4 (all passed).
- **Configuration impact:** none (test-only code; `.tmp/tests` is the existing test-only location).
- **not_run:** full suite (CI is the canonical full suite); mutants (review samples them); symlink cases needing elevation (junction cases ran).
- **Next:** one fresh cross-family review (Sol 6.1).

## Review 1 and PM triage (2026-10-07 21:00)

- Sol review FAIL (tasks/TEST_FIXTURE_CLEANUP_REVIEW_1_SOL.md), all reproduced: F1 P1 deletion not bound to the owned directory (redirected base, root junction, replacement race, optional-root fallback, shared root); F2 P2 permission restoration changes outside hard-link modes and breaks POSIX traversal; F3 P2 registry setup exceptions leak before cleanup registration; F4 P2 tracker removal by equality. The task record lacked Research evidence and Configuration audit tables.
- Ladder: Gemini used both tier-1 attempts; attempt 3 is tier 2, Sol 6.1 attempt 1. Invariant to design to (allowlist): cleanup deletes only a directory this process created directly under the real, non-redirected `<project_root>/.tmp/tests`, identified by its recorded (st_dev, st_ino), never follows or changes anything reached through a link, junction or shared inode, and never deletes the shared root.
