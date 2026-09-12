# Handoff Status

Documentation release: 0.9 English. Foundation package: 0.1.0. Application wire schema: 0.5. Runtime prompts: V06.

Sprint 1 Foundation and Contracts and Sprint 2 Qwen Vision Audit are delivered. Windows artifact/runtime and bounded RTX 5070 live gates passed. Windows/Ubuntu CPU CI is green. Sprint 3 SAM 3 is now a planning proposal pending five user decisions; Linux/H200 live validation remains a separate evidence gap.

## Implemented scope

- Sprint 1 strict request/prompt/reference/service contracts, project paths, opaque secrets, application-owned state/artifacts and stop-on-idle resources.
- Strict context-bound AuditPlan covering object, attribute, count, identity, relation, event, global and negative requirement kinds.
- Deterministic V06 audit and bounded schema-repair prompts.
- OpenAI-compatible multimodal client with explicit managed-local or external HTTPS modes, zero automatic retries, image/hash/order validation and private raw-response ownership.
- Immutable Qwen/projector manifests, official Windows llama.cpp release manifest, atomic gated acquisition and offline verification.
- Same-commit Windows/Linux llama.cpp source-build support with project-local source, cache, build, logs and promoted runtime.
- Owned llama.cpp readiness/start/stop lifecycle and Qwen image/AuditPlan smoke commands.
- Windows/Ubuntu CPU CI definition with commit-pinned GitHub actions.

## Current evidence

- Python 3.12.10 in `<project_root>/.venv`; user/system site-packages disabled.
- Runtime dependencies: `openai==3.13.0`, `huggingface-hub==1.31.0`, `httpx==0.28.1`; `pip check` passed.
- CPU suite after the CI hotfix: 306 passed, 2 platform skips, 85.03% branch-aware coverage.
- Ruff check/format, strict mypy across 22 source modules, Flake8 and compileall: passed.
- Artifact verification: Qwen/model/projector and official b10883 Windows runtime passed without network or credential access.
- Windows/RTX 5070 live image dependence: correct `fox`/`car`, 2.094-second startup, 3.281/0.703-second inference, sampled peak 2,328 MiB board VRAM and 1,813,696,512-byte process working set.
- Minimal live V06 AuditPlan on the final tracked prompt hashes: one satisfied `A fox.` requirement, `unchanged`, sampled peak 2,328 MiB board VRAM and 1,760,858,112-byte working set.
- Both final live runs stopped the owned server, returned observed board use to 0 MiB and left no `llama-server` process.
- Hugging Face public artifact acquisition was anonymous. Real Hugging Face/Gemini secret contents were not accessed; Gemini was not called.

Full evidence: [Sprint 2 test report](tests/SPRINT2_TEST_REPORT.md) and [N006](docs/note/N006-qwen35-2b-gguf-service-planning.md).

## Known limits

- Linux/H200 source build and live inference: not run.
- GitHub Windows/Ubuntu CI: defined; actual result pending push.
- The current 2-bit Qwen failed the extended production-planner gate through omitted negative/missing requirements, collapsed obligations and one truncation loop. A trusted requirement ledger or higher-quantization evaluation is an open user decision.
- External HTTPS Qwen mode: contract-tested, no live remote endpoint called.
- SAM 3 implementation has not started. Its current gated artifact/API/dependency/service proposal and decision gates are recorded in [N007](docs/note/N007-sprint3-sam3-transformers-planning.md).
- Embeddings, Gemini, local editor and end-to-end correction: not implemented.
- Windows junction and real POSIX secret-mode evidence remain platform-specific pending checks.

## Current state and handoff

- State: `PLANNING` for proposed Sprint 3.
- **Current status:** Sprint 2 and its Linux CI hotfix are delivered with green dual-platform CPU CI; Sprint 3 awaits gated-access, environment/download/live-scope, external-transport and instance-selection decisions.
- **What was already done:** Pinned Qwen artifacts, cross-platform runtime paths, audit/client/service/bootstrap code, CPU tests and final full-GPU Windows smokes. SAM 3 official APIs, gated repository metadata and current dependency candidates were inspected without installation or credential access.
- **What the next agent must do:** Record the user's five Sprint 3 decisions, reverify exact artifact/dependency pins and implement only after explicit authorization.
- **What must not be repeated:** Do not redownload Qwen artifacts, read secrets, call Gemini, use native SAM APIs, install/download SAM before approval, rerun the automatic-reasoning CUDA crash case or claim 8 GB/Linux-H200/full-pipeline quality.

## Git delivery

Sprint 2 implementation commit `c07bc6a48b0af875e539a235c9a1d44e23f93805`, delivery-status commit `9516c4dda9cdfd823aae242b179361fc631977b4` and Linux CI hotfix `0f1179a95de00a5ee9024d2f2a43c3f77fa3ad79` were pushed normally to `origin/main`. Actions run `34629947969` passed Ubuntu in 48 seconds and Windows in 1 minute 9 seconds.
