> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-QPREF implementation checks (2026-10-08)

**Current result: READY for CPU/configuration review; live/release acceptance is not claimed.**
Branch: `r3-qpref-20261008`. Continuation base: `2fcb1e5e6f345aae909e4396627d1a8bafd28651`.
The earlier pre-code results below are retained as history. The PM answer supersedes
its evidence/integration stop: composition is `not_run` in a worktree, and R3-T
is integrated at the R3 batch merge.

## Environment and source assertions

Interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`,
Python 3.12.10; pip import location under that same canonical read-only `.venv`.
No installs. Versions: pytest 9.1.1, pytest-xdist 3.8.0, Ruff 0.16.7, mypy 2.3.1,
Pydantic 2.13.5, PyYAML 6.0.3, Hypothesis 6.168.3. Environment for every Python command:
`PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `CUDA_VISIBLE_DEVICES=-1`,
`PYTHONPATH=<worktree>/src`, `TEMP=TMP=<worktree>/.tmp/r3-qpref/temp`,
`HYPOTHESIS_STORAGE_DIRECTORY=<worktree>/.tmp/r3-qpref/hypothesis` and
`MYPY_CACHE_DIR=<worktree>/.tmp/r3-qpref/mypy-cache`.

A preflight asserted the resolved package file equals
`<worktree>/src/image_correction/__init__.py`, disabled user site and the canonical
`sys.prefix`. A test-only `r3qpref_origin` plugin ran `pytest_sessionstart` in every
pytest controller/worker, asserting package origin, disabled user site, disabled
bytecode and TEMP containment. It used `QPREF_EXPECTED_SOURCE` to bind each copied
source root during mutation. PYTHONPATH additionally included only the task-local
plugin directory. No started service, model worker or owned process survives.

## Checks

`python` below denotes the absolute canonical interpreter above. All commands ran
from this worktree. Logs were task-owned scratch; their results are preserved here.

| Check | Actual command / scope | Result |
|---|---|---|
| Ruff | `python -m ruff check --no-cache tests/unit/test_config.py tests/unit/test_config_r1_edges.py tests/unit/test_editor_route_profiles.py tests/unit/test_config_preservation.py tests/unit/test_qwen21_routes.py docs/editors.md configs/README.md tasks/R3_QPREF_TASK.md tasks/R3_QPREF_CHECKS.md` | PASS after making the new alternation regex explicitly raw; final documentation check recorded below |
| Format | Same changed Python/Markdown list, `python -m ruff format --check --no-cache` | Final result recorded below; YAML is validated by the real loader, not a Python formatter |
| Configured mypy | `python -m mypy --cache-dir .tmp/r3-qpref/mypy-cache` | PASS, 174 source files; no source bytes subsequently changed |
| Initial affected suite | `python -m pytest tests/unit/test_config.py tests/unit/test_config_r1_edges.py tests/unit/test_editor_route_profiles.py tests/unit/test_config_preservation.py tests/unit/test_qwen21_routes.py -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-qpref/src -o cache_dir=.tmp/r3-qpref/pytest-cache --basetemp=.tmp/r3-qpref/pytest-continuation -n 2 -p r3qpref_origin` | 373 passed, 1 failed, 25.44 s; old request/job comparison was masked by the 3600 s request field ceiling after raising the dev job to 4500 s |
| Corrected delta | `python -m pytest tests/unit/test_config.py tests/unit/test_config_r1_edges.py tests/unit/test_qwen21_routes.py -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-qpref/src -o cache_dir=.tmp/r3-qpref/pytest-cache --basetemp=.tmp/r3-qpref/pytest-delta -n 2 -p r3qpref_origin` | PASS, 290 tests, 17.31 s; explicit valid two-route override isolates the request/job comparison; the other 84 tests already passed on unchanged bytes |
| Mutant control and eight mutants | Copied source/profile/test roots, focused profile assertion only; commands and outcomes below | Control PASS; 8/8 killed by expected failed test, no collection/import errors |
| Unchanged boundaries | YAML comparison of complete dev technical/preservation maps and editor settings with HEAD; byte comparison of H200, PM-owned records and rules with HEAD | PASS; AGENTS.md/CLAUDE.md also byte-identical |
| Whitespace | `git diff --check` | PASS before final report; final result below |
| Composition / R3-T / live | `not_run` | No worktree `runs/`; post-merge qualification and combined R3-T behaviour belong to PM |

The new checks prove Qwen-first defaults and preservation-map coverage; malformed
route elements (null, integer, Boolean, traversal), duplicate and unknown IDs;
mixed strategies on each ordered route; zero/negative/noninteger and insufficient
rounds (1/2); non-default order/rounds (4); exact candidate floor 1399 refused / 1400
accepted and job floor 4439 refused / 4440 accepted; larger budgets 1500/4800
preserved. Existing property coverage continues below the new floor and above the
API ceiling. No global Qwen-first rule or artificial round ceiling was added.

## Targeted mutation evidence

Only the four changed dev profile settings were mutated. Source, conftest and the
single profile-test module were copied with an explicit allowlist; no evidence,
credentials, models, Git metadata or environment was copied. Each subprocess used
the canonical interpreter, local TEMP, `-n 0`, copied-source `-o pythonpath` and the
per-process origin assertion. Every expected failure names the focused profile test;
collection errors and internal errors were rejected by the result classifier.

| Mutant | Changed literal | Outcome |
|---|---|---|
| M1-order-flux-first | `ordered_service_ids: [qwen-image-images-edit, flux2-klein-images-edit, sdxl-images-edit]` -> `ordered_service_ids: [flux2-klein-images-edit, qwen-image-images-edit, sdxl-images-edit]` | killed (pytest exit 1) |
| M2-order-omit-qwen | `ordered_service_ids: [qwen-image-images-edit, flux2-klein-images-edit, sdxl-images-edit]` -> `ordered_service_ids: [flux2-klein-images-edit, sdxl-images-edit]` | killed (pytest exit 1) |
| M3-rounds-too-small | `max_edit_rounds: 3` -> `max_edit_rounds: 2` | killed (pytest exit 1) |
| M4-rounds-wrong-default | `max_edit_rounds: 3` -> `max_edit_rounds: 4` | killed (pytest exit 1) |
| M5-candidate-below-floor | `candidate_timeout_seconds: 1400.0` -> `candidate_timeout_seconds: 1399.0` | killed (pytest exit 1) |
| M6-candidate-wrong-default | `candidate_timeout_seconds: 1400.0` -> `candidate_timeout_seconds: 1401.0` | killed (pytest exit 1) |
| M7-job-below-floor | `job_timeout_seconds: 4500.0` -> `job_timeout_seconds: 4439.0` | killed (pytest exit 1) |
| M8-job-missing-margin | `job_timeout_seconds: 4500.0` -> `job_timeout_seconds: 4440.0` | killed (pytest exit 1) |

Exact control/mutant commands (each source origin was asserted):

- control: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\control\tests\unit\test_editor_route_profiles.py::test_dev_profile_orders_qwen_first_with_shared_preservation -o pythonpath=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\control\src -o cache_dir=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\control\.tmp\pytest-cache --basetemp=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\control\.tmp\pytest -n 0 -p r3qpref_origin -q`; exit 0.
- M1-order-flux-first: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M1-order-flux-first\tests\unit\test_editor_route_profiles.py::test_dev_profile_orders_qwen_first_with_shared_preservation -o pythonpath=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M1-order-flux-first\src -o cache_dir=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M1-order-flux-first\.tmp\pytest-cache --basetemp=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M1-order-flux-first\.tmp\pytest -n 0 -p r3qpref_origin -q`; exit 1.
- M2-order-omit-qwen: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M2-order-omit-qwen\tests\unit\test_editor_route_profiles.py::test_dev_profile_orders_qwen_first_with_shared_preservation -o pythonpath=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M2-order-omit-qwen\src -o cache_dir=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M2-order-omit-qwen\.tmp\pytest-cache --basetemp=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M2-order-omit-qwen\.tmp\pytest -n 0 -p r3qpref_origin -q`; exit 1.
- M3-rounds-too-small: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M3-rounds-too-small\tests\unit\test_editor_route_profiles.py::test_dev_profile_orders_qwen_first_with_shared_preservation -o pythonpath=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M3-rounds-too-small\src -o cache_dir=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M3-rounds-too-small\.tmp\pytest-cache --basetemp=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M3-rounds-too-small\.tmp\pytest -n 0 -p r3qpref_origin -q`; exit 1.
- M4-rounds-wrong-default: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M4-rounds-wrong-default\tests\unit\test_editor_route_profiles.py::test_dev_profile_orders_qwen_first_with_shared_preservation -o pythonpath=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M4-rounds-wrong-default\src -o cache_dir=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M4-rounds-wrong-default\.tmp\pytest-cache --basetemp=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M4-rounds-wrong-default\.tmp\pytest -n 0 -p r3qpref_origin -q`; exit 1.
- M5-candidate-below-floor: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M5-candidate-below-floor\tests\unit\test_editor_route_profiles.py::test_dev_profile_orders_qwen_first_with_shared_preservation -o pythonpath=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M5-candidate-below-floor\src -o cache_dir=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M5-candidate-below-floor\.tmp\pytest-cache --basetemp=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M5-candidate-below-floor\.tmp\pytest -n 0 -p r3qpref_origin -q`; exit 1.
- M6-candidate-wrong-default: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M6-candidate-wrong-default\tests\unit\test_editor_route_profiles.py::test_dev_profile_orders_qwen_first_with_shared_preservation -o pythonpath=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M6-candidate-wrong-default\src -o cache_dir=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M6-candidate-wrong-default\.tmp\pytest-cache --basetemp=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M6-candidate-wrong-default\.tmp\pytest -n 0 -p r3qpref_origin -q`; exit 1.
- M7-job-below-floor: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M7-job-below-floor\tests\unit\test_editor_route_profiles.py::test_dev_profile_orders_qwen_first_with_shared_preservation -o pythonpath=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M7-job-below-floor\src -o cache_dir=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M7-job-below-floor\.tmp\pytest-cache --basetemp=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M7-job-below-floor\.tmp\pytest -n 0 -p r3qpref_origin -q`; exit 1.
- M8-job-missing-margin: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M8-job-missing-margin\tests\unit\test_editor_route_profiles.py::test_dev_profile_orders_qwen_first_with_shared_preservation -o pythonpath=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M8-job-missing-margin\src -o cache_dir=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M8-job-missing-margin\.tmp\pytest-cache --basetemp=D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-qpref\.tmp\r3-qpref\mutants\M8-job-missing-margin\.tmp\pytest -n 0 -p r3qpref_origin -q`; exit 1.

## Self-review and not_run

Reviewed all four operational changes, every acceptance criterion and audit row,
strict validation/failure paths, non-default overrides, test isolation, retained
maps/identities, docs, evidence boundaries, lifecycle, Git scope and cleanup.
No runtime/schema/dependency changes, automatic fallback or capability claim.

`not_run`: full suite (PM/CI owns it), composition (worktree has no runs), R3-T
merge/reimplementation, GPU/model/provider/network/cloud calls, Linux/H200 live,
visual/quality/performance acceptance, installs and push. Old mutants were not
replayed because their target lines did not change.

## Final local actions

Final static, cleanup and Git outcomes are appended after execution below.

## Historical pre-code checks (superseded by continuation)

Base: `8ee25ae`, branch `r3-qpref-20261008`. No runtime/configuration/test changes.

All Python commands used the absolute canonical read-only interpreter
`D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.
Environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`,
`CUDA_VISIBLE_DEVICES=-1`, `PYTHONPATH=<worktree>/src`,
`TEMP=TMP=<worktree>/.tmp/r3-qpref/temp`. No installs or live calls.

| Check | Actual command | Result |
|---|---|---|
| Interpreter/pip/import origin | `python -c` asserting resolved `image_correction.__file__ == Path.cwd()/src/image_correction/__init__.py`, printing interpreter and pip module locations | PASS: interpreter and pip under canonical `.venv`; source under this worktree |
| Evidence composition | `python scripts/check_evidence_composition.py configs/dev.yaml` | FAIL: exit 1, nine failures; raw output below |
| Ruff | `python -m ruff check --no-cache` | PASS: exit 0 |
| Format | `python -m ruff format --check --no-cache` | FAIL: exit 1, two pre-existing Markdown Python snippets in `docs/note/N025-qwen-planner-wire-schema-projection.md:34` and `docs/note/N038-vllm-sglang-gguf-multimodal.md:351`; 827 files already formatted; no formatting changes applied |
| Configured mypy scope | `python -m mypy --cache-dir <worktree>/.tmp/r3-qpref/mypy-cache` | PASS: exit 0, 174 source files |
| R3-T ancestry | `git merge-base --is-ancestor 5bf6376 HEAD` | Exit 1: accepted fix is not in this branch; source inspection confirms support deadline still reaches pipeline |
| Bound Qwen report existence | `Test-Path -LiteralPath runs/r2-final/20261006-122105/qwen-images-edit/images-edit-capability.json -PathType Leaf` | False in this worktree; canonical path exists (existence only, no validity claim) |
| Affected pytest files, 3-10 targeted mutants | not_run | Missing evidence stops implementation; there are no changed runtime/config/test lines to test or mutate |
| GPU, model, provider, network, Linux/H200, quality/performance, push | not_run | Outside authorization |

## Raw composition result

```textconfigs/dev.yaml listener sdxl FAILED ManagedServiceServerError managed editor evidence is invalid
configs/dev.yaml listener flux2-klein FAILED FluxRouteError FLUX qualification evidence is invalid
configs/dev.yaml listener qwen-image FAILED Qwen21QualificationError Qwen qualification evidence is invalid
configs/dev.yaml listener qwen-image-2048 FAILED Qwen21CapacityOneError Qwen capacity-one base evidence is invalid
configs/dev.yaml route sdxl-images-edit FAILED ExternalServiceConfigurationError OpenAI Images Edit capability evidence could not be loaded
configs/dev.yaml route flux2-klein-images-edit FAILED ExternalServiceConfigurationError OpenAI Images Edit capability evidence could not be loaded
configs/dev.yaml route qwen-image-images-edit FAILED ExternalServiceConfigurationError OpenAI Images Edit capability evidence could not be loaded
configs/dev.yaml route qwen-image-base-images-edit FAILED ExternalServiceConfigurationError OpenAI Images Edit capability evidence could not be loaded
configs/dev.yaml route qwen-image-2048-images-edit FAILED ExternalServiceConfigurationError OpenAI Images Edit capability evidence could not be loaded
failures 9

```

## Final local state

- `git diff --check`: PASS. AGENTS.md/CLAUDE.md byte-identical and unchanged.
- Cleanup: automatic approval review denied both safe PowerShell deletion forms with `blocked by policy`; reclaimed 0 bytes. Own `.tmp/r3-qpref` retained: 23 files, 180,813,129 bytes. No owned server/worker remains.
- Git: verified configured author/committer user identity; no active default hooks. `git add` failed creating canonical `.git/worktrees/r3-qpref/index.lock` (Permission denied). No staging, commit or push. Branch `r3-qpref-20261008`, HEAD `8ee25aefc177d976e927af70154396ad037dc36d`; only five documentation records changed.


### Final continuation local actions (2026-10-08)

- Final changed-file Ruff check: PASS. Final Ruff format --check: PASS, 9 applicable
  Python/Markdown files already formatted; dev YAML validated by scoped tests.
  Configured mypy: PASS (174 files); no runtime source changed afterward.
- Aggregate affected test coverage: 374 distinct tests passed on final applicable
  bytes (290 corrected-file tests in the final delta run, 84 unchanged-file tests
  in the initial run). Initial run's one stale test failure is documented above;
  no remaining test failure or skip. Copied-source control PASS; 8/8 mutants killed.
- Final pre-staging diff whitespace: PASS. Exactly ten intended files changed;
  no secrets, model files, runtime source or dependency files staged/changed.
- Cleanup: containment and no-link traversal checks measured 1870 task-owned files,
  233,650,287 bytes, zero reparse points in `.tmp/r3-qpref`. Automatic approval
  review rejected the containment-checked PowerShell recursive Remove-Item command
  with `blocked by policy` before execution. No deletion or bypass; reclaimed 0
  bytes, 233,650,287 bytes left. Reports are preserved in the two task records;
  the PM may remove this task-owned scratch tree when policy permits. No server,
  model worker or subprocess started by these checks remains running.
- Git author and committer: both verified as the configured user
  `duongve13112002 <71595470+duongve13112002@users.noreply.github.com>`. No configured
  custom hooks path or active default hooks found. Intended local message:
  `Prefer Qwen in development correction routing`, no attribution trailer.
  Actual staging/commit outcome is recorded after the attempt below. No push.

- **Actual continuation Git outcome:** `git add -- configs/dev.yaml configs/README.md
  docs/editors.md tests/unit/test_config.py tests/unit/test_config_r1_edges.py
  tests/unit/test_editor_route_profiles.py tests/unit/test_config_preservation.py
  tests/unit/test_qwen21_routes.py tasks/R3_QPREF_TASK.md tasks/R3_QPREF_CHECKS.md`
  failed (exit 128) creating canonical `.git/worktrees/r3-qpref/index.lock`:
  `Permission denied`. No commit command ran; all ten files remain unstaged.
  Branch `r3-qpref-20261008`, unchanged HEAD
  `2fcb1e5e6f345aae909e4396627d1a8bafd28651`; no commit or push.
