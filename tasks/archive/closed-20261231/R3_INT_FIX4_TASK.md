> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 INT-FIX4 attempt 1 (sonnet-intfix4)

Both clusters are test drift after merges; no product defect. Tests changed only.

## Root causes
- **Inventory (13 cases):** `198dd6f3` (R3-GEN-PIPELINE) added `GenerationPipeline.submit` calling its own `self._resolve` (submission -> `ResolvedSubmission`, `generation_pipeline.py:1098`). The name-based guard counts it as `_resolve`, so `inventory(trees) == INVENTORY_EXPECTED` failed on the unmutated tree (also in the final assertion of every control). Not a reader of automatic-reference bytes: the guard over-reports, it does not miss. Fix: one expected row `("generation_pipeline.py","submit","_resolve"): 1` with a comment.
- **Verifier select (2 tests):** `545ffbc4` (VAST-VERIFIER-ID) made the descriptor-vs-`verification.model_id` check unconditional (was skipped when alias == id) and gave it its own message `verification.model_id differs from the model_id of a vlm descriptor ...`. Fix: first test renamed `..._still_needs_the_descriptor_match` and asserts the refusal; second test's first refusal now matches `verification\.model_id differs`.

## Checks
| Check | Result |
|---|---|
| both files, full | 180 passed |
| mutant 1: real added reader module (`from ...auto_reference_access import _read as r`) in a copied src | detected: 13 failed in the inventory file |
| mutant 2: unfixed expected table (original run) | fails, as the fix is needed |
| ruff format/check on 2 files | see handoff |

## Labels
- **Current status:** fixed, unstaged in worktree `r3-int-fix4`.
- **What was already done:** root cause for both clusters, test edits, mutant.
- **What the next agent must do:** PM stages/commits `tests/unit/test_auto_reference_reader_inventory.py`, `tests/unit/test_verifier_select.py`, this file.
- **What must not be repeated:** no weakening of the inventory; do not rerun the two files.

Config audit: None (tests only). `not_run`: bisect over the older commits (cause found by `git log -S`).
