> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 CI recovery: portable tests and a cheaper, complete workflow

## Task brief

- **Task name:** CI recovery after the GitHub Actions quota returned (STATUS decisions 102-103).
- **Responsible role:** Developer (CI/test hygiene). The PM (Claude) owns acceptance, integration and Git delivery.
- **Assigned model and attempt:** Codex GPT-6 Luna (`gpt-6-luna`), tier 1, attempt 1 of 2 (AGENTS.md section 13).
  - Difficulty: easy. Test-only and workflow-only change with no runtime behavior.
  - Effort: medium, because the change must not weaken any real check while making the tests portable.
  - Review: a cross-family review by Claude Sonnet 5.5 (`sonnet-qa-medium`).
- **Preloaded skills:** read `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md` completely before editing.
- **Objective:** CI must run to completion on Ubuntu and Windows without depending on ignored local artifacts, and it must cost fewer Actions minutes.

### Evidence

Run 36798261655 for commit `71145c3`.

**Ubuntu:** 3 failed, 5027 passed, 53 skipped in 696.57 s.
- `tests/unit/test_flux_prompt_tokens.py::test_an_editor_serve_binding_counts_before_transport` fails with `ExternalServiceConfigurationError`: "the FLUX.2 Klein prompt tokenizer is not set up". The approved tokenizer lives under the ignored `models/` tree.
- `tests/unit/test_wp12_b2d_settings.py::test_the_runtime_guard_repeats_the_configuration_rule` fails for the same reason. Its first assertions build a real counter for `configs/dev.yaml`.
- `tests/unit/test_wp13_phase_c_runbook.py::test_candidate_d_hash_matches_addendum` fails with `FileNotFoundError: .tmp/wp13/candidate-D.patch`, an ignored local artifact.

**Windows:** the `Python 3.12` job ran from 00:51:39 to 01:06:53 and was cancelled by `timeout-minutes: 15`, before any result.

### Required behavior

1. **Real artifacts.** A test that needs a real ignored artifact (approved tokenizer files, local patches, model files) follows the existing pattern in `test_flux_prompt_tokens.py`: `pytest.skip("<artifact> is not installed locally")` when absent, and the full real check when present.
   - Split mixed tests: assertions that need no artifact keep running in CI. For example, the `requires prompt_tokenizer_path` refusal and the non-FLUX `None` result in `test_the_runtime_guard_repeats_the_configuration_rule` must still run without the tokenizer, if their code path raises before any tokenizer load. Verify that, and do not fake success.
   - A test double is acceptable only if it is explicitly labelled, and only if the real-artifact variant still exists and runs locally.
2. **Find every other artifact-dependent test.** Run the full suite in this worktree. It has no ignored `models/` tokenizer files and no `.tmp/wp13/`, like CI. Fix every failure that is caused only by a missing ignored artifact, in the same way. Report any failure with another cause; do not fix it silently.
3. **Workflow `.github/workflows/cpu-ci.yml`:**
   - Raise the Python job's `timeout-minutes` from 15 to 40. Its last measured duration was about 14.3 minutes on Ubuntu, and Windows is slower.
   - Add workflow-level `paths-ignore` for documentation-only changes, on both `push` and `pull_request`: `tasks/**`, `docs/**`, `**/*.md`, `.claude/**`. A mixed commit still runs, because that is how GitHub `paths-ignore` works.
   - Move the `curator-frontend` job to a new `.github/workflows/frontend-ci.yml`. It keeps its exact steps, pins and timeout, and is triggered only when `frontend/**` or that workflow file changes, on push to `main` and on `pull_request`. Add `frontend/**` to the Python workflow's `paths-ignore`.
   - In both workflows, add `concurrency: { group: ${{ github.workflow }}-${{ github.ref }}, cancel-in-progress: true }`.
   - Keep every existing check, coverage threshold, pin, environment variable and the synchronized-rules step. Do not remove or weaken any step.
4. **Lessons.** Add a `tasks/LESSONS_LEARNED.md` entry. Symptom: tests passed locally for days only because ignored artifacts existed, and CI was down. Prevention: run the suite in a fresh worktree without ignored artifacts before relying on it.

### Configuration impact

- No runtime configuration, model, provider, path, device, resource, concurrency, timeout or lifecycle setting changes.
- The CI workflow `timeout-minutes` (15 to 40) and the trigger filters are CI operational settings that live in `.github/workflows/*.yml`. Record them in the Configuration audit with their classification. The proof is the next CI run, which the PM reads once after the batched push.
- Test-only skips must name the missing artifact in their reason.

### Constraints

- Work only in this worktree: `.tmp/worktrees/ci-recovery-20261001`, branch `codex/ci-recovery`, base `3f10c3b`.
- Use the canonical project `.venv` read-only at `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`.
  - Set `PYTHONPATH` to this worktree's `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`.
  - Set `TMP`, `TEMP` and `TMPDIR` to this worktree's `.tmp/codex-tmp`, and set `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1` and `DIFFUSERS_OFFLINE=1`.
  - Assert that `image_correction` imports from this worktree's `src` before testing.
- Deselect `tests/unit/test_flux2_private_http.py::test_windows_venv_launcher_and_real_child_share_the_owned_job`. It requires a worktree-owned `.venv`; the PM runs it in the canonical checkout.
- No installs, network, GPU, cloud or secrets.
- No commit, push, stash or merge.
- Do not edit STATUS, PROJECT_CONTEXT or implementation-notes.

### Handoff required

Add a "Completion" section to this file containing:
- the changed files;
- each test change and why it is still a real check;
- the full-suite command and result line;
- ruff, format, flake8 and mypy results;
- the Configuration audit table (one row per changed value, exactly one class per row);
- the four labels **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**.

## Completion

### Work completed

- `.github/workflows/cpu-ci.yml`: increased the Python matrix timeout to 40 minutes; added documentation and frontend path ignores for both push and pull request; added workflow concurrency cancellation; moved the frontend job out without changing its steps, pins, matrix or 15-minute timeout.
- `.github/workflows/frontend-ci.yml`: added the moved frontend job with the original steps, pins, matrix and timeout. It runs on `main` pushes and pull requests only for `frontend/**` or this workflow file, and has workflow concurrency cancellation.
- `tests/unit/test_flux_prompt_tokens.py`: the editor-serve counter test now skips with the approved tokenizer named when its ignored files are absent. With those files present, it still composes the real counter and checks the configured token limit.
- `tests/unit/test_wp12_b2d_settings.py`: kept the missing-`prompt_tokenizer_path` refusal and non-FLUX `None` assertions unconditional; moved the real FLUX counter composition assertion into a separate test that skips only when the approved tokenizer is absent.
- `tests/unit/test_wp13_phase_c_runbook.py`: the frozen candidate-D patch digest test now skips with the ignored patch named when absent; when present, it still checks the full SHA-256 digest against the frozen addendum value.
- `tasks/LESSONS_LEARNED.md`: added the fresh-worktree lesson for ignored artifacts.
- No runtime modules or runtime configuration were changed.

### Results and evidence

- Import-origin preflight: passed. `image_correction.__file__` resolved to this worktree's `src/image_correction/__init__.py`.
- Unit suite command (Windows, canonical project `.venv`, required offline environment):

  ```powershell
  & $py -m pytest -q -p no:cacheprovider --basetemp=.tmp/ci-recovery-full --deselect tests/unit/test_flux2_private_http.py::test_windows_venv_launcher_and_real_child_share_the_owned_job
  ```

  Result: **56 failed, 4,983 passed, 44 skipped, 1 deselected, 3 warnings in 513.11s**. The three newly portable artifact checks skipped for the absent FLUX.2 Klein tokenizer or ignored WP13 `candidate-D.patch`; their real checks remain in place when those artifacts exist. Other pre-existing artifact-aware skips included absent Qwen processor/tokenizer files and the ignored pinned research converter.
- Failures not shown to be missing-artifact failures: most failures in `test_editor_process.py`, `test_qwen21_acquisition.py`, `test_sam3_process.py`, `test_sam3_worker.py`, and `test_windows_atomic_job_launch.py` require a worktree-owned `.venv`; this task required using the canonical project `.venv`, and those tests failed their child interpreter/path/ownership assumptions. `test_cli.py::test_doctor_reports_project_environment_without_checking_secret_values` failed because the worktree-local required `.venv` path does not exist. These were not changed or deselected.
- Additional unresolved failure: `tests/unit/test_correction_review_operator.py::test_operator_review_registers_only_current_exact_evidence` fails its registration result assertion (`2` instead of `0`) and emits only `{"status": "failed", "reason": "correction_review_registration"}`. A targeted rerun reproduced it; the underlying exception was not exposed. It is not attributed to a missing artifact and remains for PM/QA investigation.
- Static checks, each run with the required environment:
  - `ruff check src tests scripts`: passed, `All checks passed!`
  - `ruff format --check src tests scripts`: passed, `355 files already formatted`
  - `flake8 src tests`: passed, exit code 0, no diagnostics
  - `mypy`: passed, `Success: no issues found in 148 source files`
- Not run: Ubuntu CI, frontend checks, GitHub Actions workflow execution, live/model/GPU/cloud/quality/performance checks. CI workflow behavior still needs the next hosted run.

### Important decisions and configuration audit

Runtime `Configuration impact`: none; no model, provider, runtime path, device, resource, service-concurrency, runtime timeout or lifecycle setting changed. The CI-only workflow values below are operational trigger/runner settings. Their hosted behavior awaits the next CI run.

| Operational value or behavior | Configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Python job timeout is 40 minutes | `.github/workflows/cpu-ci.yml` `jobs.test.timeout-minutes` | GitHub Actions workflow schema; hosted job completion remains pending | CPU CI workflow | Next hosted CI run; not run locally | configurable |
| Python workflow skips docs-only and frontend-only changes | `.github/workflows/cpu-ci.yml` push and pull-request `paths-ignore` | GitHub Actions trigger filter semantics; mixed-change behavior not hosted-verified here | CPU CI workflow | Next hosted run; no workflow event simulation run | configurable |
| Frontend workflow runs only for frontend or its own workflow changes, on `main` push and pull request | `.github/workflows/frontend-ci.yml` `on.push` and `on.pull_request` filters | GitHub Actions trigger filter schema; hosted event selection remains pending | Frontend CI workflow | Next hosted CI run; not run locally | configurable |
| Concurrency group uses workflow name and ref and cancels in-progress run | both `.github/workflows/cpu-ci.yml` and `.github/workflows/frontend-ci.yml` `concurrency` | GitHub Actions concurrency schema; cancellation behavior remains pending hosted run | Both CI workflows | Next hosted CI run; not run locally | configurable |

No changed runtime literals exist. The workflow rows have one classification each. No runtime configuration override or failure test applies to this task.

### Four-part handoff

**Current status:** REVIEWING. Work is complete for this assignment; full-suite failures above remain explicitly open for acceptance review.

**What was already done:** Test assertions were split so missing local artifacts skip only artifact-dependent real checks; failure-path assertions still execute. Python and frontend CI workflows are separated and use the requested triggers and concurrency rules. Lessons entry and this completion report are written. Ruff, format, Flake8 and mypy pass.

**What the next agent must do:** Review the changes and investigate the non-artifact suite failures, especially the generic correction-review registration failure and tests requiring a worktree-owned `.venv`. The PM should read the next hosted CI result once after the authorized batched push to verify workflow triggers and runtime.

**What must not be repeated:** Do not treat the full-suite result as passing; do not mask the worktree-venv or correction-review failures as absent-artifact skips; do not remove the retained real tokenizer or patch hash assertions; do not rerun frontend install/E2E or hosted CI from this offline local task.

### Problems, risks and remaining work

- The requested full suite is not green in this Windows worktree with the mandated canonical interpreter; its exact result and known environment-sensitive failures are recorded above.
- The correction-review registration failure has no surfaced underlying exception and needs diagnosis.
- The new workflow triggers, cross-platform duration and cancellation behavior need hosted Ubuntu/Windows CI evidence.
- No commit, push, merge, stash or other checkout was touched, as required.
