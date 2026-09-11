# Sprint 1 Test Report

Date: 2026-09-11. Scope: Foundation and Contracts. Environment: Windows 11, Python 3.12.10, project `.venv`. Result: passed with documented platform/tool limitations.

## Environment evidence

- Interpreter: `<project_root>/.venv/Scripts/python.exe`.
- Isolated: `sys.prefix != sys.base_prefix`, user site disabled, `include-system-site-packages = false`.
- Installation/cache/temp/build/wheel artifacts: project-local `.venv/`, `.cache/pip/`, `.tmp/`, `build/` and `wheelhouse/`.
- Installed environment matches the 38-package `requirements.lock` exactly when excluding the editable project package.
- Wheelhouse contains 38 resolved Windows/Python 3.12 wheels; offline `pip --dry-run --ignore-installed --no-index --find-links wheelhouse` succeeds.
- `pip check`: passed.
- Real `.secrets` credential contents: not accessed.

## Commands and results

| Category | Command | Result |
|---|---|---|
| CPU unit/integration | `.venv\Scripts\python.exe -m pytest -q` | 145 passed, 2 skipped. |
| Coverage | `.venv\Scripts\python.exe -m pytest --cov=image_correction --cov-report=term-missing -q` | 87.83% total; 85% gate passed. |
| Lint | `.venv\Scripts\python.exe -m flake8 src tests` | Passed. |
| Compile | `.venv\Scripts\python.exe -m compileall -q src tests` | Passed. |
| Package consistency | `.venv\Scripts\python.exe -m pip check` | Passed. |
| Foundation doctor | `.venv\Scripts\python.exe -m image_correction doctor --project-root . --config configs/dev.yaml` | Passed; credential values unchecked, models unloaded, managed paths valid. |
| Service discovery | `.venv\Scripts\python.exe -m image_correction service-info` | Truthful `not_ready`; no model/capability/quality evidence claimed. |
| Ruff | `.venv\Scripts\python.exe -m ruff check src tests` | Blocked by Windows Application Control, `WinError 4551`. |
| mypy | `.venv\Scripts\python.exe -m mypy src/image_correction` | Blocked by Windows Application Control, `WinError 4551`. |

## Behavior covered

- Wire-schema 0.5 request, image metadata, hashes, policy defaults and project-relative run outputs.
- Lossless original/enhanced prompts and safe natural-language, tag, JSON, XML and opaque envelopes.
- Malformed/non-finite JSON, DTD/entity/external XML, nesting/node/size bounds and redacted diagnostics.
- Typed reference roles/edges/assertions, immutable versions, hard applicability gates, rights expiry/cloud retention, similarity non-authority and default-deny transfer.
- Project-root containment, traversal/foreign-drive/unapproved-directory rejection and configured component/secret paths without reading secret contents.
- Opaque dummy-secret loading, single-line/size/encoding constraints, Windows/POSIX permission policy and redacted errors/representations.
- Distinct liveness/readiness/capability/quality contracts, deterministic capability gating, immutable revisions, timezone-aware deadlines, retry safety and secret/path rejection in public service data.
- Real ASGI health/service-info/request validation. Unconfigured readiness returns HTTP 503; correction receipts do not echo prompts.
- Job state transitions, canonical artifact/result ownership, atomic concurrency-safe single-worker queue, duplicate/capacity/cancel/terminal behavior.
- Sync/async on-demand resources, nested leases, success/error/timeout/cancellation teardown, cancellation-shielded cleanup, stop-failure visibility/retry and warm-pool rejection.
- Integrated foundation flow terminates as `unsupported` when models are unconfigured and leaves its owned worker stopped.

## Skipped and not run

- Skipped: one symlink-escape test because the current Windows policy does not permit test symlink creation.
- Skipped: one POSIX file-mode test because POSIX permission bits are not reliable on Windows.
- Windows DACL policy was tested with synthetic ACL metadata; the real credential files were never inspected.
- Not run: Windows junction-escape integration, Linux/H200 wheel installation, Ruff/mypy on an allowed host.
- Not run by Sprint design: Qwen, SAM 3, embedding, Gemini, local editor, GPU, cloud-live, image-quality, latency or throughput tests.

## Evidence boundary

This report establishes the Sprint 1 CPU foundation only. It does not certify semantic correction quality, model compatibility, GPU fit, pixel-exact editor support or production SLA.
