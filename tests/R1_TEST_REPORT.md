# R1 Production-Reachability CPU and Frontend Verification

Status: Windows local deterministic gates passed on 2026-09-23. GitHub Actions Windows/Ubuntu matrix, real-image quality, reviewed corpus and external live deployments remain separate and are not certified by this report.

## Windows local evidence

- Project-local `.venv` Python 3.12.10: `python -m pytest -q --cov=image_correction --cov-report=term:skip-covered tests` passed **2,181 tests**, with **13 expected Windows/platform skips** and one upstream Starlette/AnyIO deprecation warning. Coverage used branch measurement; JSON exact total was **85.057862%**, above the unchanged 85.0% threshold. The separate `python -m coverage report --fail-under=85 --skip-covered` exited zero. The ignored evidence file is `.tmp/.coverage-r1-integrated-20260923-closure`.
- `python -m ruff check src tests scripts`, `python -m ruff format --check src tests scripts` (229 files), `python -m flake8 src tests`, strict `python -m mypy` across 105 source files, `python -m compileall -q src tests`, and `python -m pip check` passed after the latest test-only cases.
- The PM and independent QA added adversarial coverage for correction job owner/ETag/authorization/restart, model artifact identity/acquisition, SDXL qualification evidence, project-artifact path/race safety, resource probes and configuration overrides/failures. Focused suites passed. The fluctuating OS-assigned port in one Qwen replica test was replaced with the explicit valid boundary port 65532; the separate overflow assertion remains at 65534.
- `AGENTS.md` and `CLAUDE.md` are byte-identical. Ignore checks exclude `.secrets`, model checkpoints, `.cache`, `.tmp` and frontend-local browser/temp paths. No live model, GPU, paid cloud or real credential read occurred in this R1 closure run.

## Frontend local evidence

- TypeScript typecheck, ESLint, 42 Vitest tests, production build and all five Playwright curator workflows passed on Windows with an explicitly specified Chromium executable under `frontend/.cache`.
- The stock Playwright browser installer stalled during extraction on this host. An official browser archive was manually extracted to the project-local browser cache for the passing workflows. The executable override is now validated for nonempty, existing, regular-file containment under that cache. Default installer/startup remains a setup limitation; mocked-route UI E2E is not live Python/API/model E2E.

## Open gates and distinctions

- Ubuntu and Windows Actions results after this change are **not yet observed**. Linux/H200 and physical multi-GPU inference remain `not_run`.
- R1's SDXL -> FLUX -> evaluation-only Gemini route still needs an explicit three-route profile and live qualification. The earlier C06 SDXL/Gemini raw candidates did not satisfy semantic/canvas requirements, and no new Gemini logical call was spent here.
- Sprint 5 remains `TESTING` until a raw production-eligible local edit passes all mandatory and preservation checks plus human naturalness review. `pixel_exact` remains unsupported until the separate planned implementation and real-image evidence.
- Sprint 6 remains `TESTING`: no 400-record corpus has been activated, curator review/benchmark are outstanding, and external live embedding qualification is not represented by managed CPU contract tests.
