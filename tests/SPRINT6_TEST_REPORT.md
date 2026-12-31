# Sprint 6 Test Report

Date: 2026-09-19. Status: `TESTING`.

Sprint 6 component implementation, bounded CPU/browser verification and the exact managed checkpoint's Windows live smoke pass. This report does not certify the requested production corpus, corpus-level retrieval quality, a live external embedding provider, a real cross-stack browser/API workflow, Linux/H200, physical multi-GPU execution, production security/load or SLA.

## Scope and environment

- Windows 11, Python 3.12.10 in the project-owned `.venv`.
- Node 26.5.0 and pnpm 11.19.0 with dependency store, caches, temporary files, browsers and build output below `frontend/`.
- No real credential was opened, displayed or copied by an agent or shell tool. The project bootstrap loaded the Hugging Face token opaquely for one explicitly authorized snapshot acquisition. No paid provider call was made.
- The checked-in development curator service is store/review/audit capable. Public index, retrieval, bundle, asset-region and conflict mutation features remain disabled until their durable production adapters and data gates exist.

## Executed verification

| Category | Command or scope | Outcome | Evidence boundary |
|---|---|---|---|
| Full Python CPU/coverage | pytest-cov plus an independent `coverage report --fail-under=85` process check | **1,784 passed, 7 skipped, 85.10% coverage** | Platform skips cover unavailable Windows symlink creation and POSIX permission behavior. One upstream Starlette/AnyIO deprecation warning remains. |
| Focused knowledge/reference integration | Knowledge, retrieval, bundle and pipeline suites | **311 passed, 2 skipped** | Exercises deterministic gates, immutable snapshots, rights projection and schema 0.6 binding without a real embedding checkpoint. |
| Python static/type/package | Flake8; Ruff check; Ruff format check; strict mypy; compileall; `pip check`; synchronized AGENTS/CLAUDE; `git diff --check` | **passed** | Mypy checked 94 source files; Ruff reports 202 files formatted; the environment reports no broken requirements. |
| Frontend type/lint/unit/build | `pnpm typecheck`, `pnpm lint`, `pnpm test`, `pnpm build` through project-local wrappers | **passed; 40 Vitest tests** | Validates state, mapping, error and accessibility contracts plus the production bundle. |
| Frontend Playwright | `pnpm e2e` using the configured project test server and system Chrome | **5 passed** | Routes are deliberately mocked inside the test harness. This proves the browser workflow and client boundary, not a real Python/API/database cross-stack deployment. |
| Independent adversarial QA | Typed graph closure, media/parser hardening, bundle/rights leakage and final lifecycle/deadline review | **passed after repairs; no remaining P0/P1/P2** | Review verified prompt caller deadlines plus physical load/inference/release ownership. No result is promoted to corpus or model-quality evidence. |

The first Sprint 6 Actions run `35456012659` is not accepted as the final gate despite a green job conclusion: Ubuntu executed 1,780 tests/five skips but reported 84.99% and printed the pytest-cov threshold failure while returning process status zero. The workflow now runs a separate `coverage report --fail-under=85` command whose nonzero result is authoritative. Run `35456504075` proved that gate effective and reached 85.06% on Ubuntu, but exposed one scheduler-sensitive Gemini overlap test that observed one active coroutine because it relied on a fixed sleep. The test now uses a two-caller barrier, passes 30 consecutive focused repetitions and preserves the production assertion without changing runtime timing or configuration. Hotfix commit `bd4c966ac23c8339ecf50867eda05540df599d73` passed Actions run `35457184807`: Ubuntu passed 1,786 tests/five skips at 85.06%, Windows passed 1,790 tests/one skip at 85.11%, and both Node 24 jobs passed 40 Vitest and five Playwright tests. Static, type, compile and synchronized-rule gates passed on both operating systems; log inspection found no Node 20 or Ubuntu runner-migration annotation.

## Acceptance matrix

| Gate | Status | Notes |
|---|---|---|
| Immutable typed records, revisions and audit | passed | New content versions replace no row in place; graph identity, domain, currentness and cycle constraints fail closed. |
| JSONL/asset-bundle import security | passed, bounded CPU evidence | Traversal, link escape, archive expansion, digest mismatch, malformed media, duplicate/non-finite/deep JSON and unreviewed activation fail closed. |
| SQLite WAL store and atomic index activation | passed | Readers retain a complete old snapshot while a new snapshot is built and activated. |
| Managed/external embedding contracts | managed live passed; external contract only | OpenAI-compatible roles, exact usage, concurrency, topology and lifecycle are tested with doubles. The exact managed Qwen checkpoint additionally passed current implementation-bound Windows semantic, two-request microbatch, activity, driver/runtime and RAM/VRAM release gates. The external HTTPS provider remains `not_run`. |
| Hybrid retrieval deterministic gates | passed, synthetic evidence | Similarity cannot override lifecycle, provenance, applicability, identity, negation, version or rights conflicts. |
| Retrieval quality thresholds | **not run** | No curator-reviewed active pilot or labelled Vietnamese/English hard-negative evaluation set exists; Recall@20 and all-mandatory-covered@20 are not claimed. |
| Frozen `ReferenceBundle` and cloud isolation | passed | Accepted/rejected/review decisions, hashes, scores, facts, rights evidence and TTL are frozen. Cloud projections exclude references without transfer permission. |
| Application schema 0.5/0.6 compatibility | passed | Schema 0.6 adds prompt evidence and bundle identity; 0.5 does not silently enable retrieval. |
| Curator API/service | passed, bounded CPU evidence | Import, version, review, rights, audit and public runtime contracts use ETag/idempotency, admission and deadlines. Unsupported production capabilities remain disabled. |
| Curator SPA | passed, mocked-route browser evidence | Dashboard, graph, provenance, asset/rights/review/conflict/index/retrieval/bundle/audit flows render and handle declared error states. Real cross-stack E2E remains open. |
| Concurrent retrieval/embedding | passed with CPU doubles | At least two requests overlap or micro-batch; overload, cancellation, timeout, crash and shutdown stay bounded. |
| Corpus production pilot | **not done** | Zero records are represented as curator-approved production-active. The later user-approved 400 sourced records across uniform, landmark and food categories remain human curation work. |
| Windows managed embedding GPU live | **passed, bounded smoke** | Qualification v9/schema v3 binds current implementation SHA-256 `95d01a77fc887fff88e90ae15ed53f753c35b1a5198b6dd79489391f5f9c97a4`; exact pinned snapshot; two independent callers in one compatible batch; four positive-over-hard-negative cases; 1,255,118,848-byte peak allocated and 1,285,554,176-byte peak reserved; both zero after close; process RSS within the configured 64 MiB tolerance; NVIDIA driver 616.92. This is not the 400-record quality benchmark. |
| Linux/H200, physical multi-GPU and production load/security | **not run** | These remain Sprint 7 certification gates. |

## Configuration audit

The row-by-row operational-value audit is [Sprint 6 Configuration Audit](../tasks/archive/closed-20261231/SPRINT6_CONFIGURATION_AUDIT.md). It covers paths, import/store limits, provider and model identity, topology, RAM/VRAM, batching/concurrency, timeouts/lifecycle, retrieval fusion and budgets, bundle limits, API/gateway policy, public SPA projection and retained-literal classification. Non-default propagation or failure evidence exists for every implemented operational value.

## Sprint 5 closure carried into this report

C06 remains negative evidence. SDXL preserved the 1536x1024 canvas but replaced core composition; Gemini was visually more natural and scene-preserving but returned 1264x843. Neither raw candidate passed every deterministic and human gate. Planner usage is 3/3, image-edit usage is 4/5 and all owned processes/resources were released. Sprint 5 remains `TESTING`.

## Open release gates

- Curate and human-review the user-approved 400-record pilot across Vietnamese police/army/navy uniforms, Hanoi and other landmarks, and varied foods; report category and lifecycle counts separately.
- Build the labelled bilingual/multi-format hard-negative set and meet the declared retrieval thresholds using active records only.
- Qualify a configured external HTTPS provider without inferring remote resource ownership; retain the completed Windows managed smoke as bounded artifact/lifecycle evidence only.
- Add a real Python API/database/browser cross-stack test before describing the SPA path as full end-to-end deployment evidence.
- Complete Linux/H200, physical multi-GPU, public authentication, production security/load and SLA certification in Sprint 7.

## Handoff

- **Current status:** Sprint 6 component code is in `TESTING`; bounded CPU/static/frontend gates pass, while corpus, quality and live-service gates remain open.
- **What was already done:** Immutable knowledge/import/store, managed/external embedding boundaries, hybrid retrieval, frozen bundles, schema 0.6 pipeline binding, curator API/service and SPA are implemented and configuration-audited.
- **What the next agent must do:** Produce reviewed corpus and benchmark evidence, then run live external and real cross-stack qualification without weakening deterministic gates.
- **What must not be repeated:** Do not fabricate active records, infer quality from synthetic vectors, expose rights-denied evidence, enable unavailable feature flags, rerun paid C06 calls or represent mocked browser routes as a production E2E pass.
