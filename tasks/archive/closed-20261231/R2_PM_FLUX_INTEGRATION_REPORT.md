> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 FLUX prompt-budget: PM integration verification

Date: 2026-09-28. Scope: inherited Attempt 2 plus independently accepted Attempt 3 and the PM's separately reviewed test-only no-mask parity addition. This is Windows CPU/source acceptance, not live or release acceptance.

## Accepted behavior

- Both FLUX projections compile their exact transport text before review and recheck the selected route before trusted registration/import and provider dispatch.
- The reference projection preserves each edit's requirement association; compact/reference character and token ceilings apply together with no truncation or discarded references.
- Existing tokenizer identities, configured limits, global preservation and downstream adapter checks remain intact. No resource, provider, model, retry or lifecycle setting was changed in Attempt 3.
- Runtime hashes match QA3: `flux_reference_prompt.py` `c0a5f1d2506cf693f796baf833d74e3dd81db24d2a43e4afc49f99d43ca290de`; `correction_production.py` `4857ca56f92fa8bd3bd16b9c0f93a25752e17c5726ac57732af22df2d3e57197`; `openai_images_correction_route.py` `4fbd7895ce9d520a0160648d323ec7c2001a8191549a4e5171d930f365a3b2a8`.
- The only post-QA source/test difference is the separately reviewed no-mask test parametrization, test-file SHA-256 `aa207edf9251e05804b5113cdd33d1fa633149f02fe6ed57443648fc8d540065`.

## Actual PM commands and results

Canonical project `.venv`, Python 3.12.10 on Windows; `TMP`/`TEMP`/`TMPDIR` under `.tmp/codex-tmp`, explicit project source, user-site disabled, dependency bytecode writes disabled. Full suite ran with Hugging Face/Transformers/Diffusers offline flags. No package install or live model invocation was part of these gates.

| Command after the explicit project interpreter | Result |
|---|---|
| `-m pytest -q -o pythonpath=src -o addopts= --basetemp=.tmp/pm-flux-a3-budget-final tests/unit/test_flux_correction_prompt_budget.py` | 29 passed in 2.57 s |
| `-m ruff check src tests scripts` | Passed |
| `-m ruff format --check src tests scripts` | 355 files already formatted |
| `-m flake8 src tests` | Passed |
| `-m mypy` | Passed, 148 source files |
| `-m pytest -q --basetemp=.tmp/pm-flux-a3-full-20260928 --cov=image_correction --cov-report=term-missing --cov-fail-under=85` | **5,055 passed, 28 skipped, one warning in 619.94 s; coverage 87.64%** |
| `-m coverage report --fail-under=85 --format=total` | Exit 0, 87.64 |
| Byte equality of AGENTS.md/CLAUDE.md and required task-template sections | Passed |
| Scoped/all-diff whitespace checks | Passed; Git reports expected CRLF-to-LF normalization notices in documentation |

Skipped checks are explicit Windows symlink/permission cases, Linux process-group/procfs/POSIX cases, and eleven profile tests without an editor section. The warning is the installed Starlette test client using deprecated `anyio.abc.BlockingPortal`; it is not a failed candidate test. No dependency upgrade was attempted to hide it. No Python process remained in the post-suite process check.

Independent evidence is separate: fresh Sol/high QA3 passed 35 focused tests, five closure/adapter tests and four no-mask probes, killed association and early-cap copied-source mutants, and accepted the configuration audit. The author also killed the predispatch mutant. See `R2_FLUX_ATTEMPT3_TASK.md`, `R2_FLUX_QA3_TASK.md` and the retained ignored QA report. PM did not relabel the author's results as independent QA.

## Configuration and evidence boundaries

The row-by-row operational audit and non-default/failure tests are in `R2_FLUX_ATTEMPT3_TASK.md`; inherited contract/profile changes are audited in `R2_FLUX_PROMPT_BUDGET_TASK.md`. PM's extra change is test-only and introduces no operational setting.

All 23 previously identified editor report artifacts and WP10 remain stale under their implementation hash scopes. No historical run, authorization, report or digest was edited/rebound. Qwen-Image early preflight is the next source task; complete that before a combined GPU qualification. No GPU/served/cloud edit, visual review, frontend rerun, Ubuntu CI, Linux/H200 or physical multi-GPU test was run for this integration. The frontend was unchanged; Actions quota remains exhausted.

The user chose a shared read-only project `.venv`. Worktrees retain isolated source/temp/cache and verified import origins. Two initial duplicate `.venv` directories remain unused because tool policy rejected cleanup before execution; no deletion workaround was attempted. They are not used for acceptance tests.

## Handoff

- **Current status:** P1 accepted; P2 local integration gates passed. Git delivery is a separate PM action to the confirmed `origin/main`; a local test pass does not establish a push or CI pass.
- **What was already done:** Preserved baseline, isolated developer/QA checkouts, two-defect repair, independent review, exact source integration, durable no-mask test, full Windows/coverage and static verification.
- **What the next agent must do:** Use the PM-confirmed committed baseline for the approved Qwen preflight task; preserve its explicit settings and exact geometry/tokenizer semantics; do not run GPU while source is changing.
- **What must not be repeated:** No source mixing through shared editable installs, unapproved dependency mutations, stale evidence reuse, hidden threshold change, lost references, consumed authorization reuse or CPU-as-visual-success claim.
