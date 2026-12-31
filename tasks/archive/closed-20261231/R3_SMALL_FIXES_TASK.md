> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-SMALL-FIXES: two pre-existing test failures (merge QA 2026-11-05)

Kind: code. R-259 (CI green). Configuration impact: none (test doubles only; no runtime setting, default or literal changes).

## Cause, fix, tests

1. `test_production_composition_wires_qwen_review_guard` (tests/unit/test_qwen_prompt_preflight.py): the `SimpleNamespace` doubles drifted from production, which now reads `capabilities.mask_transport` (correction_production.py:396), `settings.count_verification`, `settings.merged_vlm` and `correction.region_replan_max_attempts`. Fix: the doubles gain `mask_transport=MaskTransport.NONE` (Qwen routes are `none`, qwen21_editor.py:1022), `count_verification=None`, `merged_vlm=None`, `region_replan_max_attempts=1`, matching the sibling helper in test_correction_production.py:1007-1048. Sweep: that sibling already carries all four; other `_load_route_capabilities` patches pass real or dataclass capability objects.
2. `test_the_status_script_prints_amounts_only` (tests/unit/test_claude_usd_budget.py): already fixed at this head (R3-CI-FIX11 pins the script ledger clock via `_script_ledger_at`); passes on the 2026-11 host. No change. Real-clock sweep of `test_claude_*.py`: `test_claude_usd_all_calls.py:406` reads `datetime.now` but credits this and the next month; `monotonic()` uses are deadlines only.

## Checks

- Worktree lacks the ignored Qwen processor, so the guard test skips there. Verified on a scratch copy with the processor copied in: before the edits it failed in turn on `mask_transport`, `count_verification`, `region_replan_max_attempts`; after, 19 passed, 1 skipped (symlink).
- Mutant (scratch): removing `mask_transport` from the double fails the test (AttributeError); the other two removals were observed failing before the fix. Not run: `NATIVE_MASK` value mutant (the test does not assert the mask flag).
- Worktree: preflight + claude_usd_budget + config_key_effect + json_depth: 291 passed, 14 skipped, 1 warning.
- Ruff check: All checks passed. `ruff format --check`: 1 file already formatted. flake8: clean. mypy (CI form, `python -m mypy`): Success, no issues in 462 source files.
- `not_run`: test_evidence_hash_scopes, configs sweep, digest-pin suites (no evidence or profile change).

## Configuration audit

No service or backend changes. Literals changed: `MaskTransport.NONE`, `1`, `None` in test doubles: `test-only`. No rows apply.
