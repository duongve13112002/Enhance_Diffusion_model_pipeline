> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-LINTFIX attempt 1 (sonnet-lintfix)

Configuration impact: None (wrapping, unused imports, one hoisted import; no setting, default or literal changed).

## Per class

| Class | Action |
|---|---|
| E501 (45) | Wrapped. 41 were trailing `# type: ignore[...]` pragmas (ruff excludes pragmas from width, flake8 does not): calls split one argument per line with a magic trailing comma so `ruff format` keeps them; the pragma sits on the offending argument line (tests are not in the mypy `files`). A few lines got a local name instead (`test_gemini_generator`, `test_prompt_enhancement_modes`, `test_verifier_select`, `test_vlm_selection_a2`). 13 `test_dino_identity_client` JSON byte strings were split into parenthesised implicit concatenation at `,"data":`. No `noqa: E501` added. |
| F401 x4 | `GEMINI_FLASH_LITE_MAX_INPUT_IMAGES` (`config.py`): kept, it is re-exported (`gemini_editor.py` and `tests/unit/test_gemini_editor.py` import it from `config`). `# noqa: F401, RUF100` on the first line of the import (RUF100 because ruff does not report `X as X` and would flag a plain F401 noqa as unused). `injected_snapshot_verifier` (2 files) and `test_owned_windows_acl`: all three are `autouse=True` fixtures (`test_owned_windows_acl` is `@pytest.fixture(autouse=True)` at `test_knowledge_auto_bundle_service.py:96`), so no test takes them as a parameter but they must stay. The existing `noqa` sat on the wrong line (flake8 reports the statement's first line), so it moved to the first line of the import with a fixture re-export comment. |
| F402 x3 | One function-level `from .flux2_editor import ...` at the top of `_validate_managed_generation_client`; both inner imports deleted. |
| F811 x1 | `test_semantic_default_a2.py`: the inner `CorrectionRequestV06` was re-imported from the same module (`image_correction.contracts`) as the earlier import in the same function, so it is the same object. Removed from the second import only. |

## Checks

- `flake8 src tests`: no output.
- `ruff check src tests scripts`: All checks passed. `ruff format --check src tests scripts`: `722 files already formatted`.
- `mypy --platform win32`, `--platform linux`: `Success: no issues found in 253 source files` (both).
- AST comparison of each edited test file against its original: identical for 14 of 18. The 4 that differ (`test_gemini_generator`, `test_prompt_enhancement_modes`, `test_verifier_select`, `test_vlm_selection_a2`) differ only by the added local names.
- pytest (changed files + test_config* + test_generation*, -n 2): 4499 passed, 2 skipped (Linux-only tests), 266 s. basetemp deleted.

## not_run

Full suite (CI is canonical). Mutants (none: no runtime logic changed).

## Handoff labels

- **Current status:** edits done; lint, format, mypy clean.
- **What was already done:** all 53 violations fixed in `src/image_correction/config.py` and 21 test files.
- **What the next agent must do:** the PM reviews the diff with whitespace ignored, reruns the gates and integrates.
- **What must not be repeated:** do not rewrap the `# type: ignore` lines without a magic trailing comma (ruff rejoins them). Do not remove the autouse-fixture imports.

## PM integration note

- The worker's `config.py` edits (F401 noqa, hoisted `flux2_editor` import) were reverted: `config.py` is in the source-hash lists of the qualification reports (`qwen21_qualification.py`, `images_edit_served_evidence.py`, `gemini_smoke.py` and others) the running GPU batch requalifies, so any byte change would make that evidence stale. `.flake8` scopes `F401,F402` to `config.py` instead; the source fix is a follow-up at the next requalification.
- PM reviewed the diff: 14 test files have an identical AST; the 4 others only add local names (checked line by line).
