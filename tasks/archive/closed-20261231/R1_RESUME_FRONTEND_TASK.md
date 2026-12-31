> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Resume: Project-local Playwright E2E Gate

## Task brief

- **Task name:** R1-05 frontend browser E2E and project-local tool closure
- **Responsible role:** Frontend QA and Developer
- **Task difficulty and assigned model:** Medium; GPT-6 Luna (`gpt-6-luna`)
- **Reasoning effort and reason:** No explicit override was set at dispatch; this completed assignment is not retroactively relabelled.
- **Objective:** Run and, if necessary, repair all five Playwright workflows using browser/package caches under the project root.
- **Current status:** R1 is resuming from `TESTING`; frontend typecheck, lint, 40 Vitest cases and build previously passed, but the project-local browser acquisition was interrupted.
- **What was already done:** `frontend/scripts/pnpm-local.mjs` contains a pending store-path fix. See `tasks/STATUS.md` and `tasks/PROJECT_CONTEXT.md` before acting.
- **Scope and affected files:** `frontend/` scripts, configuration and tests only. Do not edit Python runtime, root agent rules, shared plan/status/context or Qwen-Image-2.1 runtime.
- **Expected output:** Project-local Chromium acquisition verification, five Playwright flows, frontend typecheck/lint/Vitest/build and concise setup notes only if a real fix is needed.
- **Acceptance criteria:** Every frontend command uses project-local pnpm/npm/Playwright cache/temp/build locations; all five workflows pass; no stale system browser is silently substituted; commands and results are reported. A browser fixture passing does not count as live Python/API or image-model E2E evidence.
- **Constraints and security cautions:** Keep all artifacts below the repository root; preserve unrelated dirty files; do not inspect credentials or private images; terminate any development server or browser process started for the task.
- **What must not be repeated:** Do not rerun Python/GPU/cloud qualification or treat frontend mocked routes as production correction evidence.

### Configuration impact

The task may affect project-local pnpm/npm/Playwright cache, browser and temp paths in `frontend/scripts/pnpm-local.mjs`, `frontend/scripts/local-tool.mjs` and package scripts. Frontend operational values must be explicit in the source of truth or validated environment/profile and exercised with a non-default override or failure test if changed. Python runtime configuration impact is `None` because this brief prohibits Python runtime edits.

PM follow-up after the frontend handoff: `PLAYWRIGHT_EXECUTABLE_PATH` is an existing user-controlled test-browser path in `frontend/playwright.config.ts`. Its validated source of truth must require a regular executable file whose resolved real path remains under `frontend/.cache/playwright-browsers`. The existing non-default local-browser override and a new outside-project failure test will prove consumption and containment. No Python or production-service operational setting changes.

## Completion report

- **Work completed:** Frontend agent ran typecheck, lint, 40 baseline Vitest tests, build and five Playwright workflows with a verified project-local Chromium executable. PM closed the reported executable-path containment gap in `frontend/playwright.config.ts`, added two automated path-validation tests and documented the explicit override.
- **Result and evidence:** All five Playwright workflows pass with the local override, including a PM rerun after path validation. PM typecheck, ESLint, 42 Vitest tests and build pass. Empty, missing, outside-cache and outside-project paths are rejected before Playwright starts tests.
- **Important changes and reasons:** The stock Playwright installer stalled during Windows extraction, so the agent manually extracted its verified build 1161 archive inside the project and selected that browser explicitly. The PM validation prevents this override from selecting a system or external binary.
- **Problems, risks and remaining work:** Default Playwright startup remains setup-incomplete because Headless Shell and winldd were not installed successfully; this is not a Python/API/model E2E result. CI browser setup and Windows/Linux delivery still need observed evidence from the reviewed commit.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Playwright executable override | `PLAYWRIGHT_EXECUTABLE_PATH` consumed by `frontend/playwright.config.ts` | Resolved real path must be a regular file under project-local browser cache; empty, missing or outside path fails config load | `frontend/README.md` Windows example, Linux containment rule | `frontend/tests/playwright-config.test.ts` validates local-file override plus empty/missing/outside-cache/outside-project failures; non-default local Chromium build 1161: 5/5 Playwright pass | Configurable path with project-local safety invariant |
| Typecheck coverage of browser-path validation | `frontend/tsconfig.app.json` `include` | The validator imported by the new Vitest module must be part of the app test TypeScript project; Node config retains its own check | Frontend TypeScript project references | `node scripts/local-tool.mjs tsc -b --pretty false` passes with the config included; removing it produced TS6307 | Test/build-bound |

## Handoff

- **Current status:** R1 `TESTING`; local frontend functional gates pass with the explicit project-local browser override, while default installer setup remains incomplete on this Windows host.
- **What was already done:** Typecheck, lint, 40 Vitest tests, build and five Playwright workflows pass; PM closed the override containment finding and documented the setup path.
- **What the next agent must do:** Observe Windows/Ubuntu CI after the reviewed commit and decide whether the host-specific default installer failure needs a separate tool-setup fix.
- **What must not be repeated:** Do not claim mocked frontend E2E as live image correction or report the stock Playwright installer as passing.
