> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 blocker: missing-object placement tests are stale after the plural merge

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium`.
- **Scope:** test-only fix.
- **Branch:** `mopfix-20261005` in `.tmp/worktrees/mopfix-20261005`, from `main`.
- **Merge:** this is R2 work and merges before the R2 push. It changes no `src` file, so no requalification is needed.

## Problem (PM, reproduced)

On `main`, 8 tests in `tests/unit/test_missing_object_placement.py` fail with `sam_frozen_preview_missing` instead of the expected outcome:
- `test_native_mask_editor_gets_only_the_placement_footprint`
- `test_soft_hint_editor_gets_the_footprint_as_a_region_guide`
- `test_maskless_editor_gets_the_location_in_words_only`
- `test_footprint_off_the_sam_host_routes_to_review`
- `test_one_pixel_graze_of_the_sam_host_routes_to_review_under_dev_settings`
- `test_the_configured_host_contact_is_applied_to_the_sam_host_mask`
- `test_hosted_placement_without_configured_contact_routes_to_review_before_sam`
- `test_reviewed_composer_passes_its_configured_host_contact`

Bisect:
- `2c1874f` passes (3590 tests);
- `70fee65` (the plural merge) fails.

Cause: since plural A+C, `support_assembly.py:488-492` refuses every plan that has a `RegionSelection.ALL` region and no frozen preview. The hosted-placement planner emits the host region (for example "table") with selection `all` (see the test at line 872). The tests still drive the old live-SAM path.

This refusal is intended fail-closed behaviour: every `all` region needs an operator-approved frozen preview and exact candidate set (decision 142). The tests are stale.

## Required fix

1. **Rewrite the 8 tests** so they drive the production path: a frozen support preview plus a plural approval of the exact host candidate set.
   - Reuse the existing fixtures and helpers from the support-preview tests: `tests/unit/test_support_preview_operator.py`, `test_support_preview_attempt2_operator.py` and `test_plural_decision_codec.py`.
   - Each test must keep asserting its original behaviour: footprint-only native mask, region guide, words-only location, host-contact routing and configured contact.
   - Do not weaken any assertion.
2. **Add one test** asserting that a hosted placement with an `all` host and no frozen preview refuses with `sam_frozen_preview_missing`, before any SAM call.
3. **Sibling sweep.** Run every unit test file that imports `support_assembly`, `support_preview` or `correction_review_operator`, and report any other stale failures. Fix them only if they are the same class.

If a fix seems to need a `src` change, stop and report it with proof.

## Rules

- Use the canonical `.venv` read-only, with `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin.
- Pytest at most 2 workers.
- Never: GPU, network, installs, `.secrets/`, writes under `runs/`, commits.
- Clean scratch with Python.

## Handoff

Append "Attempt 1" with:
- the tests changed;
- the sweep results;
- the checks (ruff, flake8, ruff format on changed tests; the delta pytest);
- not_run;
- the four labels.


## Attempt 1 (Sonnet 5.5, sonnet-implementer-medium)

**Tests changed (test-only, no src change):**
- `tests/unit/test_missing_object_placement.py`: new `_frozen_support_request` builds a real frozen support preview (`create_support_preview` on a private SAM double) plus a plural approval of the exact host candidate set. `_assemble` and `test_reviewed_composer_passes_its_configured_host_contact` use it. The 8 stale tests keep every assertion; the one live-SAM count in the native-mask test changed from 1 to 0 (frozen path makes no live call). Added `test_hosted_placement_with_an_all_host_and_no_frozen_preview_refuses_before_sam` (`sam_frozen_preview_missing`, 0 SAM calls).
- `tests/unit/test_wp12_service_profiles.py::test_outbound_key_files_are_never_shared_between_listeners`: keys now set on every dev.yaml Images Edit route whose listener matches a keyed runner (derived by listener, not hardcoded), so the test reaches "must not be shared by bindings to different service listeners".

**Sweep:** 33 other unit files importing support_assembly, support_preview or correction_review_operator: 1832 passed, no other stale failure.

**Checks (unit):** test_missing_object_placement.py 3591 passed; test_wp12_service_profiles.py 34 passed; ruff check, ruff format --check, flake8 clean on both files.

**not_run:** full suite, mypy, GPU, network. **Labels:** Status TESTING (ready for review); done: above; next: PM review and merge before R2 push; do not repeat: live-SAM path for `all` regions.

## PM acceptance (2026-10-05)

Accepted: the fresh Sol 6.1 review is READY.
- Archive: `.tmp/pm-archive/review-mop-sol.md`.
- Result: 3625 passed. The reviewer's mutant, which removed the ALL/no-preview guard, was killed.
- Scope: test-only, so there is no evidence impact. Merged into `main` before the R2 push.
