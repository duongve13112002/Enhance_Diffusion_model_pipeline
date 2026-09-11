# N005: Sprint 1 Dependency and API Verification

Status: verified for the Sprint 1 CPU foundation on Windows 11. Owner: project PM. Created and accessed: 2026-09-11. Supersedes no earlier note.

## Question and purpose

Which exact Python and library versions support the implemented Sprint 1 contracts, configuration, safe parsing, ASGI endpoints and tests? Which interfaces were inspected, and what remains unverified?

This note supports `pyproject.toml`, `requirements.txt`, `requirements-dev.txt`, `requirements.lock`, the service foundation and the Sprint 1 test report. It is not evidence for Qwen, SAM 3, Gemini or local-editor inference.

## Environment and artifact containment

- Python: 3.12.10.
- Interpreter: `<project_root>/.venv/Scripts/python.exe`.
- Isolation evidence: `sys.prefix != sys.base_prefix`, `site.ENABLE_USER_SITE == false`, and `.venv/pyvenv.cfg` contains `include-system-site-packages = false`.
- Package cache: `<project_root>/.cache/pip`.
- Process temporary root during installation/tests: `<project_root>/.tmp`.
- Downloaded wheel staging: `<project_root>/wheelhouse`, 38 wheel files for the resolved development profile.
- Build output: project-local editable wheel staging under `.tmp`; no system/user package installation.
- Credential contents: not accessed. Model download and cloud access: not performed.

The first wheel-download attempt produced no wheelhouse files and installed nothing. The retry used the verified project environment/cache/temp settings, installed only into `.venv`, then successfully populated the project wheelhouse. This failed attempt is not counted as installation evidence.

## Installed and tested direct versions

| Dependency | Version | Sprint 1 use and evidence |
|---|---:|---|
| Python | 3.12.10 | Runtime, standard-library paths, hashing, JSON and lifecycle primitives. |
| Pydantic | 2.13.5 | Strict request/reference/service/config models and validators. `BaseModel.model_validate` was imported and its installed signature inspected. |
| FastAPI | 0.141.1 | Real liveness/readiness/service-info and contract-validation ASGI routes. |
| Starlette | 1.6.0 | FastAPI response layer. Its TestClient emitted an upstream deprecation warning with HTTPX, so Sprint 1 tests use HTTPX ASGI transport instead. |
| HTTPX | 0.28.1 | In-process `ASGITransport`/`AsyncClient` endpoint tests without starting a server. |
| Uvicorn | 0.52.4 | Installed runtime server dependency; no long-lived server was started in Sprint 1. |
| defusedxml | 0.7.1 | XML parsing with `forbid_dtd`, `forbid_entities` and `forbid_external`; installed `fromstring` signature inspected. |
| PyYAML | 6.0.3 | Bounded project-local configuration parsing through `safe_load`; installed signature inspected. |
| pytest | 9.1.1 | CPU unit and integration suite. |
| pytest-asyncio | 1.4.0 | Async ASGI and cancellation/cleanup tests. |
| pytest-cov | 7.1.0 / coverage 7.16.0 | Branch-aware coverage report and 85% minimum gate. |
| Flake8 | 7.3.0 | Pure-Python lint fallback; completed successfully. |
| Ruff | 0.16.7 | Installed but execution blocked by Windows Application Control (`WinError 4551`). |
| mypy | 2.3.1 | Installed but its compiled module was blocked by Windows Application Control. |

`requirements.lock` contains the 38-package result of `pip freeze --exclude-editable`; an exact comparison against the active environment passed. A `pip install --dry-run --ignore-installed --no-index --find-links wheelhouse` resolution passed, showing the pinned development profile can be resolved from the project wheelhouse on this Windows/Python target.

## Official documentation inspected

- [Pydantic model documentation](https://docs.pydantic.dev/latest/concepts/models/) confirms typed `BaseModel`, `model_validate`, model configuration and extra-field control. Pydantic validation proves structural constraints, not domain truth.
- [FastAPI async test documentation](https://fastapi.tiangolo.com/advanced/async-tests/) and [HTTPX transport documentation](https://www.python-httpx.org/advanced/transports/) support in-process async ASGI testing without a listening server.
- [defusedxml project documentation](https://github.com/tiran/defusedxml) documents hardened XML parsing. The exact installed `ElementTree.fromstring(text, forbid_dtd=False, forbid_entities=True, forbid_external=True)` signature was inspected locally.
- [PyYAML documentation](https://pyyaml.org/wiki/PyYAMLDocumentation) documents `safe_load`; Sprint 1 also adds an application-level configuration byte limit.
- [pytest documentation](https://docs.pytest.org/en/stable/) was used for the test runner and fixture configuration.

## Actual validation

- Unit/integration suite: 145 passed, 2 skipped before final repository checks.
- Skips: Windows test host did not permit symlink creation; POSIX permission-mode behavior is not applicable on Windows.
- Coverage: 87.83%; the configured 85% minimum passed.
- Flake8: passed for `src` and `tests`.
- Python compileall: passed.
- Package metadata/imports and `pip check`: passed.
- Foundation CLI doctor: passed and reported credential values unchecked, models unloaded and managed paths valid.
- Service-info CLI: returned `not_ready`, no models, no claimed capability or quality evidence.

## Decision impact and tradeoffs

The project retains Ruff and mypy in the development profile because they are useful on an allowed CI/development host, but this machine cannot claim those checks passed. Flake8 is the verified fallback for this environment. HTTPX ASGI transport replaces the deprecated TestClient path in tests and starts no resident service.

The dependency set intentionally excludes Qwen, Transformers/SAM, Hugging Face Hub and Gemini SDK packages from Sprint 1. Adding them belongs to the applicable later sprint after exact-version and hardware/service planning.

## Validation still required

- Run Ruff and mypy in CI or a host where Windows Application Control permits their binaries.
- Run Windows junction containment and POSIX secret-mode tests on capable hosts.
- Rebuild/test the wheelhouse for Linux/H200; Windows wheels are not portable to that target.
- Verify exact AI runtime libraries only in their assigned sprints.
