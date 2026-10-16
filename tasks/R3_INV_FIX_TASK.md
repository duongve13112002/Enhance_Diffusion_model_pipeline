# R3-INV-FIX: inventory rows for the concept part B modules (R-261)

- **Status:** assigned 2026-10-16. Marked `trivial` for the Step 0 stop.
- **Symptom:** at batch head `7b379c0e`, 3 inventory tests fail:
  - `tests/unit/test_config_key_effect.py::test_unreachable_modules_are_reviewed_exactly`
  - `tests/unit/test_config_key_effect.py::test_every_validated_model_is_a_scanned_root_or_a_skipped_root`
  - `tests/unit/test_json_depth.py::test_closed_capability_inventory`
- **Likely cause (B3b-2 worker finding, unverified):** `src/image_correction/concept_model_pool.py` and `src/image_correction/entailment_check.py` (concept part B) are missing from the config-effect and JSON-depth inventories.
- **Fix:** add the missing rows with a real, specific reason each; never widen an allowlist generically and never weaken a test.

## Report

**Result:** fixed. The cause is confirmed: the two concept part B modules, nothing else.

- `test_unreachable_modules_are_reviewed_exactly`: `concept_model_pool` and `entailment_check` are imported only by `scripts/retrieval_eval` (`rerank_pool`, `entailment_fit`). Rows added to `REVIEWED_UNREACHABLE` in `tests/support/config_effect_allowlist.py`.
- `test_every_validated_model_is_a_scanned_root_or_a_skipped_root`: only `concept_model_pool.ConceptModelPoolSettings` was named. Row added to `SKIPPED_ROOTS`, same precedent as `reranker.RerankerProfile`. Read from the code, every key is used by `ConceptModelPool` or its validator, so no row hides an ignored key. `tests/unit/test_concept_model_pool.py` has override and refusal tests.
- `test_closed_capability_inventory`: two `yaml.load` rows for `concept_model_pool.py` (`_member_caps`, `load_concept_model_pool`) added to `tests/fixtures/r3_depth_inventory.json`, class `YAML-separate`. `entailment_check.py` has no parser, so it needs no row.

**Checks:**
- `test_slot` pytest `tests/unit/test_config_key_effect.py tests/unit/test_json_depth.py`: 173 passed.
- `ruff check`: All checks passed!
- `ruff format --check tests/support/config_effect_allowlist.py`: "1 file already formatted".
- `flake8`: exit 0.
- Fixture parses as JSON.
- Mutants: `not_run`, because inventory rows only; the tests themselves are the check.
- Full suite: `not_run` (worktree rule, the Ubuntu CI is canonical).

**Note for the PM (not a blocker):**
- `_member_caps` reads the embedder member profile with `yaml.load(profile.read_text(...))` and no byte cap. The restorer and reranker members use capped loaders.
- YAML depth is capped at 64 by `UniqueKeySafeLoader`, and the path is forced under `configs/`.
- The file is a committed operator profile. This matches the existing uncapped `evaluation_cases` and `host_service_set` rows, so I recorded it truthfully in the row's reason instead of hiding it.
- A byte cap there is an optional follow-up; it is outside this task.

**Configuration impact:** None. Only test inventory and allowlist data changed. No runtime code, key, default, model, path or budget changed.

**Handoff labels**
- **Current status:** done in the worktree; the 3 failing tests pass; changes are committed on `r3-inv-fix-20261016`, unpushed.
- **What was already done:** cause confirmed; 4 allowlist/fixture rows added (listed above); lint run once.
- **What the next agent must do:** the PM merges the branch. Optional follow-up: add a byte cap to `_member_caps`.
- **What must not be repeated:** do not re-run the inventory diff or the two test files on the same bytes; do not widen the allowlists.
