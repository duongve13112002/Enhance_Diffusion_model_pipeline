> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-MINT-HARNESS: two-route, two-removal mint harness (test-only)

Requirements: R-252, R-050 (decisions 303b, 306, 307). Implementer `sonnet-mint-harness` (Claude Sonnet 5.5, effort high). Branch `r3-mint-harness-20261013` from `678159d6`. Uncommitted; the PM commits.

### Configuration impact

None. Tests only: no `src`, config, profile or prompt change, no new setting. No runtime defect was found, so nothing was stopped or fixed.

### Result

New `tests/unit/test_mint_two_route.py` (3 tests) closes both `not_run` gaps from `tasks/R3_COUNT_SAME_TARGET_TASK.md`.

- **Root cause of the old gap:** the mint harness swapped the stored bundle's plan, so the registered plan hash never matched the review authority (`visual_composition.py:173`), and `registration` needed a live Qwen receipt. The new harness has no swap. Labelled doubles feed the real planning step, so the bundle, the authority and the registered plan agree, and `register_automatic_plan` runs unmodified over a two-route chain `(flux2-klein-images-edit, sdxl-images-edit)`.
- **Harness (in the test module):**
  - a scripted Qwen planner, returning `count`/`entity`/`relation` items for a natural-language prompt (a tag prompt cannot bind a count to its entity);
  - a scripted plan auditor behind the real `QwenAuditService` with its fake transport, so the receipt exists;
  - the F2 count switch set in the validated profile (config hash covers it);
  - `UniqueSam`, a count `Selector` and an `InterruptedRoute` double.
- **Tests:**
  1. `test_two_removals_mint_end_to_end_to_the_editor_request` (N2): two counted removals of different targets mint on both routes. It asserts one SAM preview and two selections in plan order. The `requirement_id` of each count binding matches its plan edit. `union_mask_sha256` equals the selected instance's mask. Both routes carry identical bindings. Assembly on each stored grant is READY, the editor mask is the union of both k-selections, and the edits are `edit_requirement_0` and `edit_requirement_2`.
  2. `test_a_partial_grant_set_resumes_with_fresh_evidence_for_every_route` (N1): route 1 registration is interrupted, leaving only route 0's grant. The resume reuses route 0's grant, mints route 1 with the same count binding, reuses the frozen preview (1 SAM call in all), and asks the selector again.
  3. `test_a_complete_grant_set_resumes_without_a_new_preview_or_selection`: the complete set is reused with no new SAM or selector call.
- **Observation:** a partial-set resume does not call SAM again, because the frozen preview artifact is reused. The brief's "one SAM preview" holds. The selection is derived again.

### Checks

- `ruff check src tests scripts`: `All checks passed!` (first run). `ruff format --check` (bare, final bytes): `68 files would be reformatted, 1793 files already formatted`; all 68 are pre-existing Markdown files under `tasks/` and `docs/` (not Python, none mine; `tasks/R3_MINT_HARNESS_TASK.md` is clean). `ruff format --check src tests scripts`: `848 files already formatted`. `flake8 src tests`: rc 0, no output (first run); rerun on the final test file: rc 0.
- pytest `-n 2` on `test_mint_two_route.py`, `test_count_removal*.py`, `test_edit_batching*.py`, `test_observation_audit.py`: `400 passed in 43.50s`.
- Format: `ruff format` rewrote one expression in the new file (the `union_mask_sha256` assert); the 400-test run is on the formatted bytes.

### Mutants (scratch copy `.tmp/mint-harness/mut`, `test_mint_two_route.py` only, `-x`, deleted after)

| # | Mutant in `register_automatic_plan` | Result | Killing test |
|---|---|---|---|
| M1 | `resumed = all(` → `any(` (the named mutant) | killed | partial-set resume |
| M2 | `resumed = False and all(` (never reuse) | killed | complete-set resume |
| M3 | count approval only for the first count region | killed | N2 end to end |
| M4 | a later-route registration failure raises instead of stopping | killed | partial-set resume |
| M5 | mint only the first eligible route | killed | N2 end to end |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Route chain `(FLUX, ROUTE)` | `correction.candidate_policy.ordered_service_ids` via `automatic_fixture(chain=...)` | existing resolve | dev profile | the two-route chain is the non-default under test | test-only |
| F2 count switch | `correction.review.automatic_count_removal` (`ON`) in the resolved profile | `RuntimeSettings` validation | existing profile key | enabled in-profile; refusals stay in `test_count_removal_support.py` | test-only |
| `PICKS`, prompts, `ATOMIC_UNITS = 4`, 3 SAM instances | test fixtures | none (labelled doubles) | n/a | n/a | test-only |

No literal in a runtime path was added or changed.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Why does a two-removal mint stop at registration? | `visual_composition.py:173`, `correction_review_operator.py` (`register_automatic_plan`, `register_human_reviewed_plan`) | raw | the authority hash binds the stored plan; the registration needs a live Qwen receipt | source-verified |
| Can a tag prompt carry a count bound to its entity? | `requirement_ledger.py:392-430` | raw | the dependency is inferred only from a nested span in one segment | source-verified |

### not_run

- Full suite (worktree rule; Ubuntu CI on push is canonical). `mypy` (test-only change; not in the brief's checks).
- Live SAM, VLM and editor runs: doubles only, none is live evidence.

### Labels

- **Current status:** tests, mutants and checks done; uncommitted.
- **What was already done:** both gaps closed (N1 and N2); mutant `all`→`any` killed plus four more.
- **What the next agent must do:** the PM reviews and commits; nothing blocks.
- **What must not be repeated:** bundle-swap harnesses for a mint that must succeed; tag-format prompts for counted removals; asserting a second SAM call on a partial resume.
