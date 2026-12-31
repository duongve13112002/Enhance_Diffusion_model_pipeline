> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-POOL-CAP (trivial, P3 follow-up of R3-INV-FIX)

Requirements: R-222 (bounded parsing of untrusted or deployment input).

## Current status
New. Worktree `.tmp/worktrees/r3-pool-cap`, branch `r3-pool-cap-20261016`, base `517fe26a`.

## What was already done
- `load_concept_model_pool` (`src/image_correction/concept_model_pool.py:330`) reads bytes and refuses an empty profile or one over `_MAX_PROFILE_BYTES` before decoding.
- `_member_caps` (`:281`, embedding branch `:292`) reads the embedding member profile with `profile.read_text` and no byte cap.

## What the next agent must do
1. **Embedding branch:** read bytes, apply the same `0 < len <= _MAX_PROFILE_BYTES` check, then decode UTF-8 and parse as today.
   - An oversize or empty file raises `ConceptModelPoolError` through the existing `_check_members` wrapping.
   - Add `UnicodeError` to the caught tuple there if needed, so a bad encoding also becomes a clean `ConceptModelPoolError`.
2. **Restorer and reranker branches:** check whether `load_restorer_profile` and `load_reranker_profile` already cap bytes. If either does not, record that as a finding in this file. Do not fix it here.
3. **Tests** in the existing concept model pool test file, each through `load_concept_model_pool` with tmp fixtures under the test's own temp root:
   - an oversize embedding member profile is refused;
   - an empty embedding member profile is refused;
   - an invalid-UTF-8 embedding member profile is refused;
   - the existing happy path still passes.
4. **Checks:**
   - `test_slot` on the pool tests, `test_config_key_effect` and `test_json_depth*` (whichever exist);
   - ruff check, ruff format --check, flake8 and mypy once;
   - 3 mutants on the changed lines.
5. Fill in the handoff below. The PM commits. Workers cannot run git writes.

## Configuration impact
None. The cap reuses the existing `_MAX_PROFILE_BYTES` parser limit (protocol-bound). No profile key is added.

## What must not be repeated
Do not change the pool semantics, the footprint arithmetic or any profile. Do not run the full suite.

## Handoff (worker sonnet-pool-cap, attempt 1; PM check: diff read, accepted as trivial)

- **Result:**
  - `_member_caps` now reads bytes and refuses an empty profile or one over `_MAX_PROFILE_BYTES` before decoding. The refusal is wrapped as `ConceptModelPoolError` by `_check_members`.
  - Invalid UTF-8 needed no change: `UnicodeDecodeError` is a `ValueError`, which is already caught.
  - The `_member_caps` row in `tests/fixtures/r3_depth_inventory.json` was updated: new call text, and the reason no longer says the read has no byte cap.
- **Tests** in `tests/unit/test_concept_model_pool.py`:
  - a parametrized refusal test for an empty, an oversize (65537 bytes) and an invalid-UTF-8 embedding member profile;
  - a profile of exactly 65536 bytes still loads.
- **Checks:**
  - pool and json_depth tests: 252 passed after the fixture fix. `test_config_key_effect` passed in the first run.
  - ruff check, ruff format, flake8 and mypy (`concept_model_pool.py`) are clean.
- **Mutants:** 3 of 3 killed: `<=` to `<`, `0 <` to `0 <=`, and the cap check removed.
- **Literal classification:** `_MAX_PROFILE_BYTES` is protocol-bound (an existing parser limit). No other literal was added.
- **not_run:** the full suite (CI is the canonical run); mypy on the tests.
- **Findings:** the restorer and reranker loaders already cap bytes (`diacritics_restoration.py:281` at 65536, `reranker.py:392` at 262144).
