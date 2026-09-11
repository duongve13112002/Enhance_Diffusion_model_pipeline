# Handoff Status

Documentation release: 0.8 English. Foundation package: 0.1.0. Application wire schema: 0.5. Runtime prompts: V06.

Sprint 1 Foundation and Contracts is implemented and CPU-tested. The repository now contains application foundation source, configuration, dependencies and tests. It contains no model weights or credentials and does not yet implement or certify Qwen, SAM 3, embeddings, Gemini or a local editor.

## Implemented scope

- Strict, deeply immutable wire-schema 0.5 correction request and redacted validation receipt.
- Lossless bounded prompt envelopes for natural language, tags, JSON, XML and opaque formats.
- Typed reference concepts/edges/assertions/rights/bindings, hard applicability gates and default-deny transfer.
- Project-root path/config validation, opaque Python-only secret loading, Windows/POSIX permission checks and ignored secret files.
- Provider-neutral liveness/readiness/capability/quality contracts, deterministic request capability gates and truthful unconfigured ASGI endpoints.
- Application-owned job states, canonical run-bound artifact ownership, a concurrency-safe bounded one-worker queue and synchronous/asynchronous stop-on-idle resource managers.
- Read-only doctor/service-info CLI.

## Environment and test evidence

- Python 3.12.10 in `<project_root>/.venv`; user/system site-packages disabled.
- Cache/temp/build/wheel artifacts remained below the project root.
- Exact runtime/development requirements plus a generated 38-package environment lock.
- Ignored Windows wheelhouse: 38 files; offline resolution dry-run passed.
- Unit/integration: 145 passed, 2 platform skips.
- Coverage: 87.83%, exceeding the configured 85% gate.
- Flake8, compileall, `pip check`, CLI doctor and service-info checks: passed.
- Ruff and mypy: blocked by Windows Application Control (`WinError 4551`), not reported as passed.
- Full evidence: [Sprint 1 test report](tests/SPRINT1_TEST_REPORT.md) and [dependency note N005](docs/note/N005-sprint1-dependency-verification.md).

## Skipped or not produced

- Skipped: Windows symlink creation test and POSIX permission-mode test.
- Windows DACL decisions were exercised with synthetic ACL metadata; the real credential files were not inspected.
- Not run: Windows junction validation, Linux/H200 wheel rebuild, Ruff/mypy on an allowed host.
- Not run by Sprint design: model download, Qwen/SAM/embedding/editor inference, GPU, Gemini, cloud-live, image-quality, latency or throughput tests.
- Real `.secrets` file contents were not opened, displayed, searched, hashed, copied or staged.
- No long-lived project service or model process remains running.

## Project state

- M0 environment/discovery: done.
- M1 contracts/configuration/scheduler foundation: done.
- M2 Qwen integration: planning proposal recorded; user decisions and implementation authorization pending.
- M3-M6 SAM/editor/end-to-end acceptance and release: not started.
- Current state: `PLANNING`; Sprint 1 is delivered and Sprint 2 is proposed but not authorized for implementation.

## Git delivery

The Sprint 1 implementation was committed as `25f6f602d55ad6cbdef3b38a9fe198702bfc8257` and pushed normally to `origin/main`. The final task response reports both this implementation commit and the later state-checkpoint commit.
