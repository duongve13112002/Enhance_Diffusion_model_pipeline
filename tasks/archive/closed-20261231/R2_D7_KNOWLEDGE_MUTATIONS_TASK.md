> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 D7: Knowledge Asset-Region and Conflict Mutations

## Attempt 2 (D7b)

### Task brief and Configuration impact

- **Task name / responsible role:** R2 D7b PM-triaged fix list; implementer, Codex CLI, user-assigned `gpt-6.1-sol`, high effort, tier 2 attempt 2, medium difficulty. No subagents. High effort covers replay identity and asynchronous ownership.
- **Skills:** repository config-audit and handoff-report; template copied into `.tmp/d7b2/task-handoff.md` with Configuration impact completed before runtime edits.
- **Objective / acceptance:** close every merged Sol61/Sonnet item with tracked regressions, preserve D7a wire identity, run checks once and serially, and supply a chained manifest over ba9b3b5.
- **Current status:** REVIEWING; implementation and self-review complete, local checks pass, fresh independent delta reviews and PM integration remain.
- **What was already done:** both reviews and Sol probe source, Attempt 1, section 13, start documents, lessons and backend region replay path read. Canonical AGENTS.md equals this worktree's file by SHA-256. Branch `codex/d7b-spa-20261002`, HEAD/base `ba9b3b50b3878fcd90d0fa2d2bb77ddc062bea25`.
- **Scope / output:** OperationsPages.tsx, errors.ts, three focused test files and requested docs/task/status; uncommitted `.tmp/d7b2/candidate-manifest.json` chained to `.tmp/d7b/candidate-manifest.json`, concise `.tmp/d7b2-final.md`.
- **Constraints:** no backend/config/public-runtime/hash-scope/package/lockfile changes; no installs, external network, secrets, runs writes, GPU/providers, broad Git status, commit or push. Dependency/browser junctions remain read-only; one heavy process at a time.
- **What must not be repeated:** old probe suites, unaffected mutants or successful checks on unchanged hashes; PM runs the canonical integration suite on main.

**Configuration impact: None.** No setting, schema/default/profile or operational budget changes. Existing RuntimeConfig in `frontend/src/config/runtime.ts` supplies same-origin API path, payload/deadline/page/retrieval bounds and features; static public runtime remains unchanged. Backend KnowledgeCurationLimits and profiles remain authoritative. Request replay and cancellation change protocol/UI ownership, without adding retry counts, timers, concurrency limits or resource budgets. No model/provider/device/dtype/inference/artifact/download/output setting is touched.

### Implementation plan and decisions

Preserve `{assetId, region, assetEtag, idempotencyKey}` in a component-owned immutable tuple. Region input changes bubble through the form and clear it immediately, including edit-and-revert; asset changes unmount that form. Explicit Start a new attempt also clears it. Known fixed 4xx refusals clear it; unknown codes, transport/response failures and 5xx retain it. Success clears it. The backend at `knowledge_api.py:994-1046` loads the historical asset for replay and checks the original ETag/body before returning the existing region, so neither fresh key nor fresh head is allowed during an unchanged retry. A pin controller is aborted on replacement/unmount, passed to every read, and checked before continuing or updating state. Add fixed local vocabulary and field errors, then promote reviewer probes and cover their isolated test gaps. Restore the browser guard without weakening it. Update documentation with PM 6/6 browser evidence. Validate serially, self-review, clean scratch and hash the final candidate.

### Completion report: fix-by-fix

| PM item | Change | Tracked regression / result |
|---|---|---|
| SOL61-D7B-01 | Preserve whole tuple across uncertain response; no fresh head; reset on edits/new attempt/success/definitive refusal | `d7b-regressions`: retry committed region after asset moves (same body object/key/ETag, one head read, one committed region); four ambiguous failures; fresh head/key after edit/explicit/success. `d7b-pages`: definitive 422 refusal resets key. Passed. |
| SOL61-D7B-02 | Owned pin AbortController, cancellation guards and signal forwarding | `d7b-regressions`: delayed first read, unmount, signal aborted, release, no further reads; `d7b-pages`: replaced pin signal aborted. Passed. |
| SOL61-D7B-03 + F1 | Ten fixed messages; unknown 404 generic; server text never used | `d7b-client`: ten parameterized backend status/code pairs, confidentiality and non-gate assertions; missing-review HTTP probe now tracked. Passed. |
| F2 / M1-M3 + page gaps | Isolated regressions for missing-resource 404s, version-only mismatch and pin invalidation; card refusals, freeze conflict and create-region gate | `d7b-client`: record/asset 404 do not disable; `d7b-pages`: only revision mismatch blocks resolution, member edits clear pins, both decision codes rendered in card; `d7b-regressions`: freeze 409 safe text/no success and region-create 404 gate. Passed. |
| F4 | Nonblank label/summary errors instead of silent returns | `d7b-pages`: whitespace-only label and summary refuse with a field alert and no mutation. Passed. |
| F5 | Restored `playwright-config.test.ts` to exact base bytes | Byte equality with `git show ba9b3b5:...` verified. Path-scoped checkout failed on canonical index.lock permissions; direct base-blob restoration changed only the permitted file, no index mutation. Real-filesystem tests `not_run` here, PM main integration. |
| F3 | Correct SPA delivery/retry docs and historical browser claims | knowledge-platform, frontend README, implementation notes and Attempt 1 now account for PM `.tmp/d7b/pm-e2e-rerun.md`: 6/6 using `frontend/.tmp/d7b-playwright.config.ts`. Attempt 2 also 6/6 once. |

All requested codes exist; none skipped. Source/status confirmation in `knowledge_api.py`: review_not_found 404 (1212), bundle_not_found 404 (1521), invalid_import 422 (901; also an HTTP 200 validation-report code at 874), production_service_unavailable 503 (1725-1728), record_kind_changed 422 (848), record_not_editable 409 (842-845, 1121-1124), retrieval_limit_exceeded 422 (1490-1491), review_stale 409 (1223), review_submission_invalid 409 (1175-1178), rights_identity_changed 422 (1114-1115). No backend edits or Python execution.

Eight preserved Sol probes are now tracked in `d7b-regressions.test.tsx`; both reviewers' overlapping refusal/gate probes and Sonnet's three isolated gaps are in tracked tests. Sonnet's real-resource mapping probe is represented by the existing region/conflict/closed-decision mapping regressions. Old reviewer probe files/suites are superseded (`not_run`), not replayed.

### Checks and harness

Windows CPU/jsdom/mock_contract only. Node 26.5.0; existing pinned React 19.1.1, Testing Library 16.2.0, TypeScript 5.7.3, Vite 6.1.0, Vitest 3.0.5, Playwright 1.51.1. Existing client signal contract and installed APIs are exercised by typecheck/tests; no new package/API dependency.

All checks from frontend through `scripts/local-tool.mjs`, one heavy process at a time. `.tmp/d7b2/run-check.ps1` redirects logs to `.tmp/d7b2`. A task-only NODE_OPTIONS CommonJS preload skips exactly the wrapper's mkdir on the existing browser junction (stat verifies it is a directory), forwards other calls unchanged and redirects Node child TEMP/TMP/TMPDIR to frontend/.tmp/d7b2/os-temp; NODE_COMPILE_CACHE is worktree-local. It never modifies shared files. Initial Windows backslash quoting prevented tool startup; using a forward-slash absolute preload path corrected only the harness. ESM Vite uses runner loader; CJS Vitest compiles in memory, cacheDir `.tmp/d7b2/vitest-cache`, include `tests/**/*.test.{ts,tsx}`, exclude only `tests/playwright-config.test.ts`, jsdom/setup/automatic JSX unchanged. Explicit browser selection is confined to the preexisting task-owned Playwright config, with outputs moved to `.tmp/d7b2/playwright` and one worker.

| Command after `node scripts/local-tool.mjs` | Result | Report |
|---|---|---|
| `eslint . --max-warnings=0` | exit 0 | `.tmp/d7b2/lint.log` |
| `tsc -b --pretty false` | exit 0 | `typecheck.log` |
| `vitest run --config .tmp/d7b-vitest.cjs --maxWorkers=1 --minWorkers=1 --no-file-parallelism` | 128 passed, 8 files; exit 0 | `vitest.log` |
| `vite build --configLoader runner` | 48 modules; exit 0 | `build.log` |
| `playwright test --config .tmp/d7b-playwright.config.ts` | 6/6 passed once; exit 0 | `e2e.log` |

The restored two browser-containment tests are excluded solely to avoid junction writes, not reported as passes. PM runs them on main. The full Vitest suite otherwise ran once. E2E finished all tests but preview teardown stalled again; the run-owned web-server Node PID 20868 was stopped, allowing Playwright exit 0 (2.0m). Recorded worker/main PIDs 39908/17504 and preview PID are absent afterwards. CIM/network process inspection was denied; no system-wide lifecycle claim. Router future warnings and Node deprecation/color warnings are non-failing.

### Configuration audit delta

No configurable value changed; the delta is behavioral. All original configuration rows remain unchanged, with original override/failure coverage and the additional regressions below.

| Operational value or behavior | Configuration path/source | Validation | Example/profile | Override or failure evidence | Retained-literal class |
|---|---|---|---|---|---|
| Complete create replay, explicit abandonment and refusal reset | Versioned If-Match/Idempotency-Key; no setting | Original tuple retained; fixed 4xx only; HTTP 400/500 boundary is protocol-bound | All existing profiles unchanged | committed retry, four ambiguous cases, edit/explicit/success, definitive 422 refusal; M01/M02/M06 | protocol-bound |
| Cancel replaced/abandoned pin reads | Existing KnowledgeClient.getRecord signal; no budget | Abort on unmount/replacement; guard loop/catch/finally | Existing RuntimeConfig.requestTimeoutMs unchanged | delayed-read/unmount and replacement; M03 | safety-bound |
| Ten fixed messages and sanitized unknown 404 | Backend fixed code/status vocabulary; no setting | own-property lookup; no server body/message | Every current profile unchanged | ten actual-status contract tests, unknown/inherited code and missing-resource 404s; M04 | safety-bound |
| Member text invalidates pins; current/active eligibility retained | Existing D7a pins/head rules; no setting | clear pins on edit; version-only blocker asserted | Existing curation features unchanged | isolated pin edit and version mismatch; M05 | safety-bound |
| Nonblank label/summary and new-attempt control text | Existing required protocol fields | trim checks return explicit local field errors | No added profile field | both whitespace failures; no create calls | protocol-bound |
| Harness paths, serial schedule, restored guard exclusion | Temporary test harness, no runtime setting | original-source reject hook; no junction mkdir or fixture writes | Test-only; base production browser guard unchanged | eight eligible test files, six browser cases, six focused mutants, base-byte equality | test-only |

Existing normalized bounds, enum values, minimum two members, UUID generation and HTTP/schema keys remain protocol-bound. Fixed sanitized guidance/eligibility/cancellation is safety-bound. Fixture IDs, dates, synthetic geometry, caches and browser paths are test-only. No material default, ignored setting, artifact-bound identity, defect or unclassified literal is introduced.

### Targeted mutants

Copied only frontend/src to frontend/.tmp/d7b2/copied/src. The pre-resolver redirects source imports; load rejects any original candidate source and logs every copied origin. Six serial runs through local-tool, each one focused file/test, one worker; source restored between runs. `.tmp/d7b2/mutation-results.json` records original/mutant SHA-256, exact argv, copied origin, status and assertion; M01-M06 logs confirm all six kills.

| Mutant | Target | Focused result |
|---|---|---|
| M01 | Fresh key on unchanged retry | same-key assertion fails |
| M02 | Fresh ETag on unchanged retry | replay double rejects mismatched ETag; expected created success absent |
| M03 | Skip unmount abort | aborted signal assertion fails |
| M04 | Missing review uses gate text | exact local-guidance assertion fails |
| M05 | Skip pin clear on member edit (Sonnet M3) | loaded-pin absence assertion fails |
| M06 | Skip tuple reset on form edit | fresh-head read count fails |

Attempt 1 author mutants and Sonnet M1/M2 replay: `not_run`, unchanged runtime targets. M1/M2 regression assertions directly cover their specific faulty predicates; only changed lines were mutated. Other reviewer/author runners and old probe suites are superseded, not a permanent replay suite.

### Single-pass self-review and handoff

| Dimension | Evidence / outcome |
|---|---|
| Correctness and every fix | Whole-tuple retry and all seven PM rows mapped above; tracked assertions and six sensitivity checks pass. No known implementation blocker. |
| Edge/failure paths | Ambiguous transport/5xx/unknown-4xx/oversized-response retained; fixed refusal clears; edit-and-revert resets; head movement replays once; field errors and stale-only eligibility covered. |
| Security / secrets | Fixed own-property vocabulary, sanitized unknowns, existing same-origin/encoded-ID/client boundary; no secrets, installs, network/provider calls or authorization expansion. |
| Evidence / compatibility | Backend historical replay source is authoritative; original key/body/ETag preserved; protected Git diff empty, base guard bytes match, no evidence rebound. |
| Configuration / literals | None impact; six behavior rows classified and tested; existing defaults/profiles untouched. |
| Lifecycle / concurrency | Pin loop stops after abort even when delayed test read ignores signal; catch/finally skip aborted state updates; replaced signal verified. Existing pending guards and request bounds unchanged. Owned preview stopped; test processes exited. |
| Tests / platform limits | Serial Windows mock/browser evidence only; real store, Linux, live services, quality/performance remain unqualified. |
| Documentation / maintainability | Existing hooks/types reused; no package change; PM 6/6 evidence and new retry contract documented once; historical mock rewrite reverted. |

- **Current status:** REVIEWING. Uncommitted candidate; manifest and final cleanup/result report under `.tmp/d7b2` and `.tmp/d7b2-final.md`.
- **What was already done:** all triaged fixes, tracked reviewer regressions, serial checks, six mutants, row-by-row audit and self-review. PM's old 6/6 remains accounted for and this attempt also passed 6/6.
- **What the next agent must do:** verify manifest chain; two fresh reviews limited to these fixes and regressions (P2 rule); PM runs restored browser-containment tests on main, then integrates. Consult cleanup.json for any retained owned scratch.
- **What must not be repeated:** old reviewer probes/runners, unaffected mutants, successful full frontend/E2E checks on identical hashes, protected edits, junction writes, installs, secrets/provider/GPU/network work, commit/push or evidence rebinding.
- **not_run:** real-filesystem browser guard in junctioned worktree; old probes/mutants as specified; full Python/canonical integration suite, Linux execution, real backend/store, cloud/model/GPU/provider, quality/performance; fresh delta reviews; commit/push. Cleanup evidence is recorded in `.tmp/d7b2/cleanup.json` and the final handoff.

**Cleanup result:** 10,831,599 bytes reclaimed (partial tree removal plus dist and temporary drivers). Copied source and compile cache are gone. Three files / 467,742 bytes remain: frontend/.tmp/d7b2/playwright/report/index.html (467,067), playwright/results/.last-run.json (45), vitest-cache/results.json (630); empty/restricted os-temp/Intel directories remain too. The whole-tree command encountered “Access to the path is denied.” Automatic approval review rejected the follow-up removal of the owned Playwright/Vitest directories before execution with **“blocked by policy.”** No alternate deletion or escalation followed. The small `.tmp/d7b2/cleanup.ps1` driver remains; existing TS build metadata, other agents' scratch and both junctions were preserved. Exact reports: cleanup.json and cleanup-remaining.json. Restored guard content is byte-equal to the base and absent from the semantic candidate diff.

## Attempt 1 (D7b)

### Task brief

- **Task name:** R2 D7b curator SPA for asset regions and conflicts.
- **Responsible role:** implementer, Codex CLI; user assignment GPT-6.1 Sol, tier 2, attempt 1.
- **Task difficulty and assigned model:** medium, moderate risk authorization UI; GPT-6.1 Sol.
- **Reasoning effort and reason:** high; exact reviewed backend pins, preconditions and refusal boundaries.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** region listing/create, conflict register/resolve/dismiss and dashboard count over D7a `ba9b3b5`.
- **Current status:** REVIEWING (historical Attempt 1, superseded by Attempt 2). PM browser rerun passed 6/6; its fix list is addressed below.
- **What was already done:** contract/source inspection; base and branch verified.
- **Scope and affected files:** frontend source, focused Vitest/Playwright fixtures, frontend documentation and task/plan/status handoffs.
- **Expected output:** uncommitted candidate, SHA-256 manifest and concise `.tmp/d7b-final.md`.
- **Acceptance criteria:** exact wire bodies and headers; safe fixed errors; disabled gates; server-owned limits; focused tests and one serial E2E run; 3-6 copied-source mutants.
- **Constraints and security cautions:** no backend/config/hash-scope/public runtime edits, secrets, installs, provider/GPU calls, runs edits, commit/push or junction writes; one heavy process at a time.
- **What must not be repeated:** D7a review/qualification, broad Git status, full Python suite or unrelated mutants.

### Configuration impact

No backend setting/profile changes. `KnowledgeCurationLimits` in `src/image_correction/config.py` remains authoritative and is not exposed by the public API, so the UI does not invent deployment bounds. Existing `RuntimeConfig` in `frontend/src/config/runtime.ts` supplies API base path, page size, payload bytes, timeout and feature flags. `frontend/public/runtime-config.json` remains byte-identical (curation flags false). Normalized geometry, roles/types, member uniqueness and minimum two members are protocol constraints. No model/provider/device/resource/inference/retry/cache/output/lifecycle setting is added; existing same-origin requests and cancellation are reused. A gate-code 404 disables the affected feature; fixed refusal messages never render server bodies.

### Implementation plan

1. Add typed region input/resource and conflict input/resource; map D7a envelopes and preserve server staleness, pins, decisions and ETags. Correct createRegion to return a region.
2. Add paged lists and exact create/decision methods. Send asset/first-member/conflict If-Match and create Idempotency-Key. Replace server-supplied error text with fixed local messages for every reachable refusal.
3. Replace obsolete forms with normalized box/role/optional links and ordered member registration; fetch members to pin knowledge revisions. Show current pins and active winner eligibility, mandatory reasons and closed states. Disable features on 404, block duplicate pending actions, refresh after mutations.
4. Add mapping/client/page regression tests, stateful fake fixtures and a Playwright region/register/resolve/dismiss workflow. Use only existing dependencies/APIs already used in the pinned React/Testing Library/Playwright versions.
5. Run lint, typecheck, test, build in order, then E2E once with one worker; run 3-6 focused mutants on copied source serially. Self-review all dimensions, update frontend docs once, remove owned scratch and freeze changed tracked/new files against ba9b3b5.

### Completion report

- **Work completed:** D7a region/conflict types, mappings and client methods; normalized region form/list/staleness; explicit member-pin registration, active-current supersession and reasoned dismissal; paginated curation lists and closed decisions; safe local refusal messages and 404 gates; stateful fake fixtures, 55 D7b Vitest cases and a new combined browser workflow. Dashboard's existing count field is covered, with stateful fake counts. The historical browser-path mock rewrite is reverted to base bytes in Attempt 2; its real-filesystem tests are reserved for main integration. Frontend docs updated once; backend, profiles, dependency manifests, public runtime config and qualification scopes unchanged.
- **Result and evidence:** final lint and typecheck exit 0; final Vitest **97 passed / 8 files**, including 8 page cases, 44 client cases and 3 mapping cases; build exit 0, 48 modules. Six unique focused copied-source mutants killed with asserted origins. One browser execution: **5 passed, 1 failed**; its new workflow timed out waiting for the exact asset label before any mutation. Explicit accessible names for Asset/Role/Conflict type were added afterwards and pass unit/static/build checks. The corrected workflow subsequently passed in the PM rerun: **6/6** with `frontend/.tmp/d7b-playwright.config.ts`, report `.tmp/d7b/pm-e2e-rerun.md`. That supersedes the browser blocker; both first reviews supplied the Attempt 2 fix list.
- **Important changes and reasons:** deployment curation bounds are server-owned because the public API does not expose them. Pins are loaded as knowledge record revisions, not nested content versions. Creates retain their key on unchanged failed retries and reset after success. A disabled-feature 404 is distinct from record/asset-not-found errors. Every HTTP failure uses local fixed text, never server messages. Use of the provided dependency/browser junctions is read-only.
- **Problems, risks and remaining work:** The PM completed the corrected D7b browser run and both first reviews; fresh delta review of Attempt 2 remains before acceptance. The initial E2E harness startup failed without executing tests (relative cwd/testDir); it was corrected before the single test execution. Playwright then finished its tests but waited on the preview server; stopping the owned Vite PID allowed reporting and exit. No product timeout/lifecycle setting was changed. No live backend, Linux/browser portability, provider or model qualification is claimed.

### Exact checks and harness

All commands ran from `frontend/`, serially, through `scripts/local-tool.mjs`; no installation or dependency-junction modification. Node 26.5.0, TypeScript 5.7.3, Vite 6.1.0, Vitest 3.0.5 and Playwright 1.51.1. Existing React/useRef/state and Testing Library/Playwright APIs were verified against the installed pinned packages and checks; no new dependency or model API. Tool temp/cache paths remain in the worktree.

1. `node scripts/local-tool.mjs eslint . --max-warnings=0` -> exit 0 (`.tmp/d7b/lint-final.log`).
2. `node scripts/local-tool.mjs tsc -b --pretty false` -> exit 0 (`typecheck-final.log`).
3. `node scripts/local-tool.mjs vitest run --config .tmp/d7b-vitest.cjs --maxWorkers=1 --minWorkers=1 --no-file-parallelism` -> 97 passed (`test-final-bytes.log`).
4. `node scripts/local-tool.mjs tsc -b`, then `node scripts/local-tool.mjs vite build --configLoader runner` -> exit 0 (`build-final.log`).
5. `node scripts/local-tool.mjs playwright test --config .tmp/d7b-playwright.config.ts --workers=1` -> 5 passed, 1 failed (`e2e-final.log`). Post-label-fix E2E: not_run. Initial harness startup log `e2e.log` has zero executed tests.

Vite's default ESM config loader tried to write `node_modules/.vite-temp` and was denied; no junction bytes were changed. The task-owned CJS Vitest config used `module.exports = {cacheDir: ".cache/vitest", esbuild:{jsx:"automatic"}, test:{environment:"jsdom",setupFiles:["./tests/setup.ts"],include:["tests/**/*.test.{ts,tsx}"]}}`, compiling configuration in memory. The Playwright harness spread the existing config with explicit frontend cwd/testDir/result/report paths, workers 1/fullyParallel false, the authorized junction's `chromium-1161/chrome-win/chrome.exe` launch path and Vite preview `--configLoader runner`. The original containment guard and all package scripts remain unchanged. Scratch harness deletion was policy-blocked; retained paths are inventoried below and these instructions preserve reproducibility.

Development failures are retained in the logs: fixture Response-body reuse and filesystem named/default export interop were repaired; path-resolution mocks do no filesystem writes. Lint/typecheck initially caught fixture typing/import issues. Final checks cover the corrected bytes. A full unit run was repeated only after the accessible-name source fix; no E2E test or unrelated backend mutant was repeated.

### Configuration audit

No backend setting, profile, material default, device/model/provider/resource/inference policy or runtime flag changed. All new TS literals are classified below. Labels and JSON keys are protocol-bound presentation/schema vocabulary; fixture IDs/dates/numbers/browser paths and harness alterations are test-only. There are no artifact-bound or defect literals and no unclassified operational values.

| Operational value or behavior | Configuration path/source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Existing API path, request payload bytes and deadline | RuntimeConfig in frontend/src/config/runtime.ts | Existing validated same-origin path, finite bounds and bounded requests | Static public profile unchanged | client.test oversized request/response and transport tests; d7b-client non-default path/4096-byte/1000ms profile | configurable |
| Curation list page size/cursor | Existing RuntimeConfig.pageSize; D7a cursor/limit | Client forwards runtime page size and cursor; maps resource pages | Static profile unchanged; test pageSize 7 | d7b-client `maps paged lists using the runtime page-size override` | configurable |
| Runtime feature flags and backend-disabled gate | Existing RuntimeConfig.features.assetRegions/conflicts; HTTP 404 not_found | App's existing runtime gate; affected forms/actions hidden after backend gate; missing records remain errors | Static curation flags remain false | d7b-pages list/create conflict gates and region gate; d7b-client gate/validation/unknown failure test; protected-path invariant | configurable |
| Geometry, role and label/optional typed links | D7a RegionCreateBody/NormalizedRegionBox/ReferenceRole; KnowledgeCurationLimits unchanged | Finite [0,1] ordered positive box locally; configured area/count/link bounds refused by server, not mirrored | Backend profiles unchanged; no public limit invented | region mapping malformed/NaN refusal; pages order and server minimum-area refusal; client all four region refusal codes | protocol-bound |
| Conflict type, unique ordered 2..N members and exact pins | D7a ConflictCreateBody/ConflictPayload | Load current getRecord revisions; ordinary same-domain members; server configured member/summary/byte bounds authoritative | All backend profiles unchanged | pages three-member first-ETag registration and duplicates; mapping N pins/malformed coverage; client member/summary/payload refusals | protocol-bound |
| Mutation preconditions and create keys | If-Match/Idempotency-Key wire headers | Asset ETag, first member ETag, conflict ETag; UUID key per create; reuse unchanged failed request, reset successful key | Existing gateway/same-origin profile | client exact body/header tests; pages idempotent failed retry; M01-M03 | protocol-bound |
| Region response, staleness, decision enums and reasons | curator-record-resource-v1 / knowledge-v1 | Region resource rather than mapped asset; strict stale boolean; preserve ordered pins, ETags, resolution/dismissal reason; no closed mutation | Versioned API, no setting | d7b-mapping three cases; client decision bodies; pages resolve/closed decision; M04 | protocol-bound |
| Active-current supersession, stale dismissal and pending actions | Existing backend head/active guards; no new resource budget | Winner eligible only when active/current; every member required current/active; nonempty decision reason; UI pending disabled; backend remains final authority | Existing enabled backend profiles unchanged | pages stale/inactive dismissal and active winner/reason; M06; fixed backend refusal tests | safety-bound |
| Fixed refusal messages and 404/422 fallback | D7a fixed error codes/statuses; frontend/src/api/errors.ts | Never render server error message/body; own-property lookup prevents inherited code values; no payload-specific error text | All profiles | 40 fixed-code HTTP cases; unknown/422/__proto__/404 test; M05 | safety-bound |
| Dashboard open-conflict count | Existing DashboardSnapshot.unresolvedConflicts | Render backend count; stateful fake updates open statuses | Existing public runtime flags unchanged | pages dashboard count; browser fixture count update passed in the PM 6/6 rerun | protocol-bound |
| Read-only test tooling/browser fixture paths and one-worker schedule | Task-owned temporary harness; existing package scripts | CJS config in memory; Vite runner loader; base real-filesystem guard restored in Attempt 2 and not_run locally; authorized browser read only | Test harness only, never public runtime | final serial checks; browser guard file/external-cache refusal tests; E2E startup corrected, one failing execution recorded | test-only |

### Targeted mutants and self-review

Each run copied only `frontend/src` to `frontend/.tmp/d7b-mutants/src`. A Vite alias redirected every test import and a pre-load hook rejected any original source path; logs enumerate the copied origins. No copied dependency tree or junction mutation. Results include original/mutant SHA-256, argv and observed assertion. Commands used one worker, one focused file and a space-free `-t` regex.

| ID | Changed TS mutation | Focused test | Result |
|---|---|---|---|
| M01 | Drop region If-Match | d7b-client / creates.a.region.resource | killed |
| M02 | Drop conflict create Idempotency-Key | d7b-client / sends first-member | killed |
| M03 | Drop supersession reason | d7b-client / sends first-member | killed |
| M04 | Force stale false | d7b-mapping / preserves region staleness | killed |
| M05 | Replace loser-reference refusal message | d7b-client / maps.fixed.refusal.conflict_loser_referenced | killed |
| M06 | Skip all-members active/current eligibility | d7b-pages / blocks.stale.or.inactive | killed |

M01/M05/M06's initial filters split at spaces through the Windows `.cmd` shell, selecting extra files/cases; their corrected focused runs supersede those initial logs. M06 was initially labelled NOT KILLED because its matcher throws `Error: expect(element)`, although its target assertion did fail. The final result is based on the recorded assertion, not that label. M02-M04 already ran one file/one target assertion and were not replayed. All other D7a/unrelated mutants are not_run (unchanged/out of scope). No broad mutant suite was run.

| Review dimension | Evidence / outcome |
|---|---|
| Correctness and acceptance | All scope functions implemented; 55 D7b unit cases and six killed mutants. Historical browser failure superseded by the PM 6/6 rerun; Attempt 2 closes review findings. |
| Edge/failure paths | Ordered N pins, duplicates, malformed geometry/resources, stale/inactive members, reason/closed guards, server-configured refusals, list cursor and gate tests; pass. |
| Security and secrets | No credentials, backend/provider/install/network calls; same-origin requests, encoded IDs, both mutation headers, fixed messages and inherited-code guard; pass. |
| Evidence binding/compatibility | D7a protected-path Git diff empty; asset knowledge revision differs from nested content version in fixtures; current ETags/pins preserved; no evidence rebinding or backend write; pass. |
| Configuration | Every row above classified/tested; public flags and backend bounds unchanged; no hidden default; pass. |
| Lifecycle/concurrency/cleanup | Pending actions bounded by existing client timeout; effect loads receive AbortSignal; no model/worker pool. Owned preview PID stopped after Playwright teardown stalled, recorded worker/main PIDs exited. Scratch cleanup inventory below. No system-wide process-census claim (CIM access denied). |
| Tests/platform | Serial lint/typecheck/97-unit/build and six copied mutants pass; one browser suite 5 pass/1 fail. Linux/live/quality/performance not_run. |
| Docs/maintainability | Existing components/dependencies reused; frontend README and notes record wire/gate/server-limit behavior and the PM passing E2E rerun; pass. |

### Cleanup

Resolved every cleanup target under this worktree and rejected reparse points before deletion; no dependency/browser junction was targeted. Removed the copied mutant source/cache, initial nested scratch report, build output, TS build caches and Vitest cache. Explicit successful removals reclaimed 438,652 bytes; partial removal of frontend/.tmp reclaimed another 575,562 bytes, for **1,014,214 bytes** total. The task-owned preview/main/worker PIDs 37964, 39024, 12960 and 6048 are gone. Browser trace/report output was incomplete until the stalled preview server was stopped; its failure log and small screenshot are retained as evidence.

Initial recursive frontend/.tmp removal hit `Access to the path is denied.` Follow-up cleanup commands, including explicit harness-file removal, were rejected before execution by automatic approval review with `blocked by policy`; no approval escalation or junction/permission workaround was attempted. **8,340,497 bytes / 958 files** remain in frontend/.tmp, including Intel/, node-compile-cache/, playwright/ and the two harness files; `.tmp/d7b/cleanup.ps1` (2,179 bytes) also remains. Full file inventory: `.tmp/d7b/cleanup-remaining.json`; successful/failed targets: `cleanup.json`. The combined retained scratch is **8,342,676 bytes**. Logs/manifests/audit reports and `.tmp/d7b/e2e-failure.png` are intentional cited evidence, not cleanup targets. PM cleanup when allowed remains pending.

### Handoff

- **Current status:** REVIEWING, superseded by Attempt 2. Uncommitted candidate on codex/d7b-spa-20261002, base ba9b3b5; PM browser rerun passed 6/6.
- **What was already done:** frontend implementation, 97 passing unit tests, static/build checks, six unique killed copied-source mutants, Configuration audit and self-review; one failing browser run and its accessible-name fix recorded. Manifest at `.tmp/d7b/candidate-manifest.json`; concise handoff `.tmp/d7b-final.md`.
- **What the next agent must do:** verify the Attempt 2 chained manifest and arrange fresh delta review, then PM acceptance. The PM already tested the complete new mocked browser workflow.
- **What must not be repeated:** broad/full Python suites, backend/config/hash-scope edits, unaffected mutants, repeated whole E2E suite without authorization, junction writes/installs, secret inspection, commit/push or stale qualification rebinding.
- **not_run:** live browser/backend integration (mocked PM rerun passed); live Python backend/store integration; Linux; providers/GPU/model/cloud/quality/performance; fresh Attempt 2 delta review; commit/push (explicitly forbidden).

Source: [R2 capability audit](R2_CAPABILITY_AUDIT_REPORT.md) item D7. User decision 105 item 4 (2026-10-01) asks for a tracked task. Plan R2 position: after D6, before the P8 Astra audit. This position is a PM proposal.

## Task brief

- **Task name:** D7, define or retire the knowledge asset-region and conflict mutation routes.
- **Responsible role:** BA/PM first, for the decision and contract; a developer second, for implementation.
- **Task difficulty and assigned model:** medium-hard. A contract and schema change in the knowledge service. Tier 2: GPT-6.1 Sol first, after the user picks an option.
- **Reasoning effort and reason:** high, because it touches a durable `knowledge-v1` record schema and the curator API.
- **Preloaded skills:** `config-audit` and `handoff-report`.
- **Objective:** the plan (`tasks/IMPLEMENTATION_PLAN.md`, Sprint 6) promises asset-region and conflict-registry mutation. Today both routes answer 501 behind `enable_asset_regions: false` and `enable_conflicts: false` (`configs/dev.yaml`). The reason given is that `knowledge-v1` defines no durable record for them (`docs/knowledge-platform.md`). Nothing defers them by decision.
- **Options for the user:**
  - **A. Implement (PM recommendation if the curator workflow needs regions or conflicts):**
    - define versioned durable records (a new `knowledge-v2` contract or an additive `knowledge-v1` extension), with immutable audit history;
    - add the mutation routes with authorization and validation;
    - enable the flags in the relevant profiles;
    - add CPU contract tests and curator SPA tests.
  - **B. Retire:** record a user decision that removes both mutations from the plan, keep the 501 routes or remove them, and update the plan and docs.
- **Current status:** `PLANNING`, awaiting the user decision.
- **What was already done:** the capability audit (read-only).
- **Scope and affected files (option A):**
  - `contracts/` (knowledge schema);
  - the knowledge store and service modules under `src/image_correction/`;
  - the curator frontend;
  - `configs/*.yaml`;
  - `docs/knowledge-platform.md`;
  - focused tests.
- **Expected output:** the recorded decision. For option A, a reviewed candidate as well.
- **Acceptance criteria:**
  - No plan promise is left without a route, a contract or a decision.
  - For option A: durable, audited records, fail-closed authorization, and override tests for both flags.
- **Constraints and security cautions:**
  - Curator mutations require the existing service-key and authorization checks.
  - Keep data under the project root.
  - Do not mark any record production-active without curator approval.
- **What must not be repeated:** the capability audit.

### Configuration impact

Option A changes `knowledge.api.enable_asset_regions` and `knowledge.api.enable_conflicts` (schema in `src/image_correction/config.py`; profiles `configs/dev.yaml` and the knowledge service profiles). Each needs an example and a non-default override test. It may also need new limits, such as region count and conflict payload size, as validated configuration.

Option B: none beyond removing the plan item and the docs.

## Handoff

- **Current status:** `PLANNING`, awaiting the user decision (A or B).
- **What was already done:** the audit.
- **What the next agent must do:** nothing until the user decides.
- **What must not be repeated:** re-auditing the routes.

## User decision and design (2026-10-02)

**User decision 114 item 3:** option A, implement. The user answered the design questions on 2026-10-02:
1. An open conflict that touches a selected candidate's asset, or its `assertion_ids`, **refuses the bundle freeze with 409 `open_conflict`**. The bundle contract is unchanged, and already-frozen bundles stay immutable.
2. Region geometry is a **normalized box only**: `x0<x1`, `y0<y1`, values in [0,1], finite, with a configured minimum area. Polygons and masks are deferred.
3. **The same curator** may flag, resolve and approve. Two-person control waits for Sprint 7.
4. Conflicts are **registered by hand**. Automatic suggestions are deferred.
5. Scheduling follows user decision 114 item 4: D7 merges before P4b.

**Design** (read-only Plan agent, 2026-10-02; file:line references are relative to main `36baa75`):
- **Contract:** additive `knowledge-v1`. Two new kinds, `asset_region` and `conflict`, are added to the union in `knowledge_contracts.py:53-63, 272-284`.
  - No existing model changes and no new `KnowledgeRecord` field, because any change would alter stored ETags (`knowledge_store.py:1334-1338`).
  - Store `_SCHEMA_VERSION` goes from 3 to 4, with 3 migratable (`knowledge_store.py:166-167, 955-961`). Tables are unchanged.
  - Add a golden test showing that a stored record's ETag and payload hash stay the same.
- **`asset_region`:**
  - Pins `asset_id`, `asset_version_id` and `asset_sha256`.
  - Has a `label`, a `role` taken from `ReferenceRole` (`references.py:80-88`), the box `geometry`, and a display `selector` derived by the server.
  - Has optional `assertion_ids` and `concept_ids`.
  - Uses the normal lifecycle and review. Staleness (the asset head has moved) is computed on read.
- **`conflict`:**
  - Has `conflict_type` from: version, identity, jurisdiction, context, negation, provenance, rights (`docs/knowledge-platform.md:70`).
  - Has 2 to N unique `member_record_ids`, each with a pinned version, and a `summary`.
  - Status maps to lifecycle: open = draft, resolved = active and approved with a `resolution`, dismissed = withdrawn and approved with a reason.
  - **Resolution is one atomic transaction.** Each losing member gets a new `superseded` revision, approved, with an unchanged payload. The winner must already be active. Stale pins answer 409 `conflict_stale`; an inactive member answers 409 `conflict_member_not_active`.
- **API** (`knowledge_api.py`; replaces the 501 routes at 294-307, 878-891 and 1042-1063):
  - The feature gate answers 404 when a flag is off; a test must prove the gate runs before body validation.
  - `_require_actor` on every route; `If-Match` on mutations; `Idempotency-Key` on creates, with ids derived from actor and key.
  - Routes: `GET`/`POST /assets/{id}/regions`, `GET`/`POST /conflicts`, `POST /conflicts/{id}/supersession`, `POST /conflicts/{id}/dismissal`.
  - The dashboard counts open conflicts (today it hard-codes 0 at `:709`).
  - The generic PUT, review and import routes reject the new kinds as specified.
  - `create_versions` gains optional `guard_heads`; the operation hash is unchanged when it is empty.
  - An `asyncio.Lock` serializes region and conflict creation, relying on the single-worker server.
- **Index:** filter the new kinds out before link validation in `knowledge_index.py:351`. A region on a withdrawn asset must not fail the build.
- **Configuration:**
  - `knowledge.api.enable_asset_regions` and `enable_conflicts` (`config.py:3802-3803`).
  - A new required `knowledge.api.curation_limits` block: `max_regions_per_asset`, `region_min_normalized_area`, `max_region_links`, `max_conflict_members` (at least 2), `max_conflict_summary_chars`, `max_conflict_payload_bytes` (no larger than `public_max_payload_bytes`).
  - Contract models also carry hard ceilings.
  - Flags are `true` in `dev.yaml`, `services/knowledge.example.yaml`, `external-knowledge.example.yaml` and `linux-h200.yaml`. Every profile with `knowledge.api` gets the limits block.
  - The two startup refusals (`knowledge_api.py:579-580`, `knowledge_server.py:138-139`) become an equality check between the runtime document's features and the flags.
  - Do not touch `knowledge_runtime.py`, which is in the embedding evidence scope.
- **Hash scope:** `config.py` and `knowledge_*.py` are in the Images Edit, Qwen HTTP, FLUX HTTP and Gemini scopes. **Add no new module**: `test_evidence_hash_scopes.py:306` requires each scope to equal the full import closure.
- **SPA (D7b):** extend `types.ts`, `mapping.ts`, `client.ts` and `OperationsPages.tsx`. Fix `createRegion`'s response mapping. Add Vitest and Playwright tests, and update `fakeClient.ts` and the `curator.spec.ts` fixtures. `public/runtime-config.json` stays false.
- **Tests and mutants:** as listed in the design. Contracts, store migration and atomicity, index filtering, the API (gate, auth, `If-Match`, idempotency, every limit with a non-default override, supersession refusals, the bundle 409), server configuration, and the SPA.
- **Split:**
  - D7a (backend): tier 2, GPT-6.1 Sol first, effort high.
  - D7b (SPA): the same implementer family.
  - Review: a fresh Sol 6.1 plus Opus 5.5, because the work is high-risk (durable schema and authorization).
## Attempt 1 (D7a)

### Task brief

- **Task name:** R2 D7a knowledge asset regions and conflict registry backend.
- **Responsible role:** implementer, Codex CLI, GPT-6.1 Sol, tier 2, attempt 1.
- **Task difficulty and assigned model:** moderately hard/high-risk durable schema and authorization; GPT-6.1 Sol.
- **Reasoning effort and reason:** high; preserve immutable identities, atomic decisions and evidence closure.
- **Preloaded skills:** repository `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** implement the approved additive knowledge-v1 backend design above, without re-auditing it.
- **Current status:** IMPLEMENTING.
- **What was already done:** read the decision/design, project rules, lessons and existing contracts/store/API/index/server composition.
- **Scope and affected files:** existing knowledge modules except knowledge_runtime.py; config.py; all YAML profiles with knowledge.api; focused unit tests; contracts and backend documentation. No frontend changes or new runtime module.
- **Expected output:** uncommitted candidate, focused/static/mutation evidence, hashed manifest and D7b wire handoff.
- **Acceptance criteria:** unchanged legacy payload/ETag; schema 3-to-4 preservation; guarded atomic supersession; disabled gate before body validation; authenticated/idempotent routes with optimistic preconditions; limits enforced and tested; open-conflict freeze refusal; unchanged import closures.
- **Constraints and security cautions:** worktree only; canonical venv read-only; one pytest process; no secrets, installs, network, GPU/provider calls, runs/edits, real ledgers, commit/push or broad git status. Remove owned scratch.
- **What must not be repeated:** capability/design audit, full suite, prior broad mutant suites or live qualifications.

### Configuration impact

Source of truth: `KnowledgeApiSettings` plus new `KnowledgeCurationLimits` in `src/image_correction/config.py`. Required settings: `knowledge.api.enable_asset_regions`, `enable_conflicts`, and `curation_limits.max_regions_per_asset`, `region_min_normalized_area`, `max_region_links`, `max_conflict_members`, `max_conflict_summary_chars`, `max_conflict_payload_bytes`. All existing profiles containing knowledge.api receive explicit limits; dev, services/knowledge.example, external-knowledge.example and linux-h200 enable both flags. Every limit gets a non-default behavior override and failure test; both flags get disabled/mismatch tests. Payload bytes cannot exceed public_max_payload_bytes; member count cannot exceed atomic store transaction capacity including the conflict revision. Contract ceilings are bounded parser/protocol constants. Creation serialization uses the existing explicit single server worker. No model/provider/path/device/GPU/dtype/inference/deadline/resource-lifecycle setting changes: curation uses the existing bounded CPU store and service boundary, with no model work.

### Implementation plan

1. Add immutable region/box/conflict/resolution payload contracts and identities, preserving all existing model fields and legacy serialization.
2. Upgrade metadata only to store schema 4, retaining schema-3 commit tokens; add optional transaction head guards with backward-compatible empty operation hashing.
3. Add required finite/strict curation limits and profiles. Implement feature-gated routes, actor checks, deterministic create identities, pinned references, limit enforcement, read-time staleness and atomic resolution/dismissal. Reject bypass through generic edits/import/review (region review remains the normal lifecycle).
4. Filter curation kinds before index link validation; refuse new bundle freezes for open conflicts affecting selected assets/assertions in the concrete production service.
5. Add focused contract/store/API/index/server/config tests, golden/migration/rollback evidence and 8-10 changed-line mutants on an origin-asserted copy. Run focused knowledge/evidence closure and prescribed lint/type checks only.
6. Single-pass self-review every dimension and audit row, update docs once, remove owned scratch, write manifest and concise D7b handoff. No Git publication.

### Completion report

- **Work completed:** additive asset-region/box/conflict/resolution contracts and identity/link validation; schema 4 migration preserving schema-3 commit tokens and all old records/audit/idempotency; optional transaction head guards with legacy empty-guard operation hashing; required configuration and twelve profile blocks; authenticated feature-gated curator API; atomic supersession/dismissal; index filtering and concrete open-conflict bundle refusal. README, contract index and knowledge-platform docs now describe the backend and D7b wire shapes. No runtime module added; knowledge_runtime.py and frontend unchanged.
- **Result and evidence:** final focused CPU/unit/mock suite: 335 passed, 6 Windows symlink skips, one existing Starlette deprecation warning. The additive legacy golden also verifies the base store's operation hash (focused one-test delta: 1 passed). Ten targeted mutants killed, all with child preflight and pytest autouse import-origin assertions. Evidence under `.tmp/d7a/`: focused-final.log, operation-golden.log, mutation-results.json, M01-M10 logs, static-results.json, lint/format/type logs, self-review-invariants.json and candidate-manifest.json. Final static checks passed; cleanup is policy-blocked and inventoried below.
- **Important changes and reasons:** the first ordered member supplies the conflict-create HTTP ETag; every member is guarded transactionally. Idempotent creates replay their immutable first revision. Complete bounded curation scans refuse overflow, closing the self-review count/authorization truncation finding. Both importer paths reject curator-owned records. Conflict members share a domain and ordinary-record kind; region/member historical pins are verified in the store as well as at the API.
- **Problems, risks and remaining work:** no known runtime D7a blocker after self-review; independent Sol 6.1 and Opus 5.5 reviews remain pending. Scratch deletion was rejected by execution policy; 431 retained paths totaling about 378.81 MiB are listed in .tmp/d7a/cleanup.json, with 0 bytes reclaimed. D7b and affected live evidence requalification are not part of this candidate. The knowledge-only validation covers all twelve relevant profile blocks; full-profile validation of external editor examples was not claimed (the SGLang Qwen example refuses its already-missing prompt contract). Startup/API features agree; frontend/runtime fixture updates belong to D7b.

### Exact checks and provenance

Every Python command used `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` read-only, after an executable/source-origin assertion. Environment: `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TMP=TEMP=TMPDIR=<worktree>\.tmp\d7a\os-temp`; Ruff/mypy caches were also worktree-local. Pytest was always one process, with `-p no:cacheprovider`, a unique `--basetemp`, and no `-n`.

Final focused command: `python -m pytest tests/unit/test_knowledge_api.py tests/unit/test_knowledge_contracts.py tests/unit/test_knowledge_store.py tests/unit/test_knowledge_import.py tests/unit/test_knowledge_index.py tests/unit/test_knowledge_runtime.py tests/unit/test_knowledge_server.py tests/unit/test_evidence_hash_scopes.py -p no:cacheprovider --basetemp=.tmp/d7a/pytest-focused-final -q` -> **335 passed, 6 skipped** (93.61 seconds). Subsequent test-only delta added the base operation-hash constant to the same migration golden: `python -m pytest tests/unit/test_knowledge_store.py::test_schema_three_migration_preserves_legacy_golden_records_etags_audit_and_tokens -p no:cacheprovider --basetemp=.tmp/d7a/pytest-operation-golden -q` -> **1 passed**. No runtime bytes changed after the final focused run.

Required static commands: `python -m flake8 src tests`; `python -m ruff check src tests scripts`; `python -m ruff format --check src tests scripts`; `python -m mypy --platform win32 src`; `python -m mypy --platform linux src`. All exited 0: flake8 clean, Ruff clean, 378 files formatted, each mypy platform clean over 153 source files. `git diff --check` and AST comparisons verify 21 pre-existing contract classes unchanged (excluding the additive record-kind enum), unchanged protected scopes, no new runtime module and byte-identical AGENTS.md/CLAUDE.md.

Development failures retained truthfully: the first new-API run had five test-helper failures (a wrong import location and nonexistent list_versions helper); corrected helpers then passed. The first aggregate run had 324 passes, 6 skips and one fixture failure because its reduced public payload limit did not reduce the new conflict bound; the fixture now overrides and verifies all six curation limits. A new profile probe initially validated unrelated full editor profiles and hit the existing SGLang Qwen prompt-contract omission; the tracked test now validates the touched KnowledgeSettings blocks. Preflight lint found formatting/import issues; final checks cover the corrected bytes. No implementation gate was weakened for these failures.

### Configuration audit

All configurable rows below are required, strict and declared in every one of the twelve profiles with knowledge.api. The defaults shown are profile values, never hidden source defaults. The four enabled profiles are dev.yaml, services/knowledge.example.yaml, external-knowledge.example.yaml and linux-h200.yaml; all other existing profiles retain disabled flags. `test_every_checked_in_knowledge_api_profile_declares_curation_limits` validates their KnowledgeSettings blocks.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and failure test | Retained-literal class |
|---|---|---|---|---|---|
| Asset-region feature, enabled in four profiles | knowledge.api.enable_asset_regions | Required StrictBool; runtime feature equality | Four named profiles true; other eight false | test_curation_feature_flags_can_be_disabled_at_composition; test_public_curation_flags_must_equal_backend; test_disabled_curation_gate_precedes_body_validation | configurable |
| Conflict feature, enabled in four profiles | knowledge.api.enable_conflicts | Required StrictBool; runtime feature equality | Same twelve profiles | Same flag override/mismatch/gate tests, parametrized for conflicts | configurable |
| 128 current region identities per asset | knowledge.api.curation_limits.max_regions_per_asset | Required StrictInt, 1..4096; complete count under creation lock | All twelve profiles | test_region_count_limit_nondefault_and_normal_review (1); test_concurrent_region_creates_enforce_count_once; test_every_curation_limit_is_required_and_invalid_values_fail | configurable |
| Minimum normalized box area 0.0001 | knowledge.api.curation_limits.region_min_normalized_area | Required StrictFloat, finite, 0<area<=1 | All twelve profiles | test_region_limits_nondefault_failure (0.3 refuses 0.25); test_every_curation_limit_is_required_and_invalid_values_fail; test_curation_limits_finite_and_payload_cross_boundary | configurable |
| 32 combined assertion/concept links | knowledge.api.curation_limits.max_region_links | Required StrictInt, 1..256; unique typed same-domain links | All twelve profiles | test_region_limits_nondefault_failure (1 refuses 2); test_region_link_validation_and_generic_edit_refusal; test_every_curation_limit_is_required_and_invalid_values_fail | configurable |
| 32 pinned conflict members | knowledge.api.curation_limits.max_conflict_members | Required StrictInt, 2..256; unique pins; <= store transaction bound | All twelve profiles | test_conflict_limits_nondefault_failure (2 refuses 3); test_curation_member_limit_cannot_exceed_atomic_store_capacity; test_every_curation_limit_is_required_and_invalid_values_fail | configurable |
| 2048 conflict summary characters | knowledge.api.curation_limits.max_conflict_summary_chars | Required StrictInt, 1..4096; payload/body text ceiling | All twelve profiles | test_conflict_limits_nondefault_failure (3 refuses 4); test_every_curation_limit_is_required_and_invalid_values_fail; test_curation_contracts_have_hard_ceilings_and_unique_pins | configurable |
| 65536 canonical conflict payload bytes | knowledge.api.curation_limits.max_conflict_payload_bytes | Required StrictInt, 1..65536; <= public_max_payload_bytes; includes decisions | All twelve profiles | test_conflict_limits_nondefault_failure (100); test_curation_limits_finite_and_payload_cross_boundary; test_every_curation_limit_is_required_and_invalid_values_fail; test_conflict_contract_payload_byte_ceiling_is_independent_of_member_count | configurable |
| Existing API scan bound now requires completeness for curation authorization/counts | knowledge.api.record_scan_limit | Existing positive bounded setting <= store.max_read_records; refuse overfull scan | Existing row in all twelve profiles | test_curation_complete_scan_enforces_nondefault_api_bound (7 refuses 8); test_complete_curation_scan_refuses_truncation; test_bundle_freeze_refuses_incomplete_conflict_scan (1) | configurable |
| Single-worker creation serialization | knowledge.api.server_workers | Existing Literal[1]; one asyncio.Lock, no new worker default | Existing row in all twelve profiles | test_concurrent_region_creates_enforce_count_once; existing server settings tests | safety-bound |
| Additive payload geometry/text/list ceilings and lifecycle states | knowledge_contracts.py wire schema | Geometry 0..1, finite, strict positive dimensions; 2..256 members, 256 links, 4096 summary/reason chars, 65536 bytes; region label 1024/selector 4096; existing RegistryId/hash constraints | Versioned contract, not a profile setting | Region invalid geometry; hard-ceiling/unique-pin/byte-ceiling tests; forged asset pin and supersession refusal tests | protocol-bound |
| Store schema version 4 and migratable 1/2/3, empty guard compatibility | knowledge_store.py schema/operation identity | No record/table rewrite, token retention; incompatible newer store refuses; guards checked under BEGIN IMMEDIATE | Approved additive schema, not a profile setting | test_schema_three_migration_preserves_legacy_golden_records_etags_audit_and_tokens; existing migration/newer-schema tests; test_guard_heads_check_unwritten_winner_inside_transaction | protocol-bound |
| Actor/ETag/idempotency authority, atomic decisions, full scan sentinel and conflict freeze refusal | Dedicated curator routes and guarded store transaction | Authenticated actor; first revision/create keys; every pin guarded; incomplete scans refuse; rollback all writes; frozen replay preserved | Existing service boundary; no extra setting | Actor/header/idempotency tests; midway rollback, stale/inactive/winner refusals; open-conflict freeze and incomplete-scan tests; M01-M10 | safety-bound |

Additional retained-literal inventory: wire discriminators, conflict-type/status names, route/header/error strings, mapping/schema/resource versions, optional empty links/null decisions, revision-one and derived-ID syntax, box-selector separators and JSON operation keys are **protocol-bound**. Deployment numbers in the twelve YAML blocks are **configurable**. One extra scan row is a **safety-bound** completeness sentinel, not a new deployment budget. Fixture values and mutant alterations are **test-only**. No new artifact-bound identity, hardcoded credential/path/device/provider choice, hidden material default or unclassified literal remains. No model, endpoint, GPU topology, dtype, RAM/VRAM, inference, retry/deadline, cache/output directory or backend load/unload setting changes. Every non-default curation value also reaches the assembled runtime in test_non_default_knowledge_overrides_reach_runtime.

### Targeted mutants

Serial copied tree `.tmp/d7a/mutants-copied`; each child asserted its target module path before pytest, and an autouse pytest fixture reasserted it in the test process. Each command was `python -m pytest -p no:cacheprovider -o pythonpath=<copy>/src --basetemp=<copy>/.tmp/<M-id> tests/unit/<focused node> -q`, with no parallel workers. mutation-results.json records the original/mutant hashes, origin assertion, node and exit code. All ten exited 1 on the intended focused test and were counted as killed.

| Mutant | Changed line / focused target | Result |
|---|---|---|
| M01 | Mount disabled region routes / test_disabled_curation_gate_precedes_body_validation | killed |
| M02 | Mint actor for absent principal / test_curation_reads_require_actor_even_without_gateway_requirement | killed |
| M03 | Skip unwritten-head guard / test_guard_heads_check_unwritten_winner_inside_transaction | killed |
| M04 | Ignore minimum region area / test_region_limits_nondefault_failure area case | killed |
| M05 | Ignore active-member gate / test_supersession_refuses_bad_members_without_partial_write inactive case | killed |
| M06 | Omit losing revisions / test_conflict_create_resolve_is_atomic_and_preserves_loser_payload | killed |
| M07 | Commit between record insert and audit / test_conflict_mid_transaction_failure_rolls_back_every_head_and_audit | killed |
| M08 | Reinsert a schema-3 commit token / schema-three legacy golden | killed |
| M09 | Include curation in active link validation / test_index_filters_curation_before_links_on_withdrawn_asset | killed |
| M10 | Disable open-conflict freeze guard / selected asset open-conflict freeze case | killed |

Earlier task mutants and whole-suite mutant replays: **not_run**, unchanged targets/out of scope. M08 did not require replay for the subsequent test-only operation-hash assertion: its runtime target did not change. Mutants are evidence of test sensitivity, not substitutes for the tracked regression suite.

### Single-pass self-review coverage

| Dimension | Checked and evidence | Outcome |
|---|---|---|
| Correctness and acceptance criteria | Additive contracts, API lifecycle/resource mapping, historical pins, dashboard, index ordering and selected asset/all assertion freeze cases; focused suite and mutants | Pass; legacy models unchanged |
| Edge/failure paths | Malformed disabled bodies, missing identity/headers, wrong kind/link/winner, stale pins, inactive members, bad bounds, replay conflicts and mid-transaction failure | Pass; no partial supersession |
| Security/secrets | Existing gateway identity and transport boundary retained; every knowledge router route requires actor; dedicated route/import/review restrictions; dummy CPU fixtures only; no secret inspection | Pass |
| Evidence binding | Exact asset/member pins; unchanged legacy ETag, payload and operation hashes; schema token preservation; evidence closure tests; module AST/protected-scope checks | Pass; affected live hashes now stale |
| Configuration | All audit rows and all twelve knowledge profile blocks, non-default runtime/API effects and failure tests; no material source defaults | Pass |
| Lifecycle/cleanup | Owned-thread drain and single-worker lock reuse; no model work, install, GPU/provider/network call or persistent development service started; cleanup report retained | Lifecycle passed; cleanup policy-blocked, retained paths inventoried |
| Tests/platforms | Serial focused Windows CPU tests, origin-asserted copied mutants, lint/format and win32/Linux mypy | Linux execution remains not_run |
| Docs/maintainability | Existing modules only, no dependency change; D7b shapes, limits, review boundaries and stale qualifications documented once | Pass; D7b remains separate |

### Handoff

- **Current status:** REVIEWING; author candidate ready for fresh Sol 6.1 and Opus 5.5 review, not integration/release acceptance.
- **What was already done:** backend implementation, all configuration evidence, serial focused/mutation checks and single-pass self-review; final source is frozen, candidate manifest and concise handoff prepared.
- **What the next agent must do:** verify manifest hashes, perform the two independent reviews, then implement D7b against the documented shapes. PM owns integration and eventual requalification/publication.
- **What must not be repeated:** design/capability audit, full suite in this worktree, broad mutant replay, credential inspection, live calls or rebinding old qualification evidence. No commit/push is authorized.
- **not_run:** full suite; Linux CPU execution; GPU/cloud/provider/loopback external qualification; quality/performance; SPA/Vitest/Playwright; independent agent reviews; commit/push. Reasons: explicit D7a scope and environment/network/publication constraints. Six symlink cases are skipped with host privilege evidence, not inferred Linux passes.

### Final check and cleanup status

- flake8 src tests: PASS (exit 0).
- ruff check src tests scripts: PASS (exit 0).
- ruff format --check src tests scripts: PASS (378 files already formatted).
- mypy --platform win32 src: PASS (153 source files).
- mypy --platform linux src: PASS (153 source files). This is type analysis, not Linux execution.
- Scratch cleanup: **blocked_by_execution_policy**. The native PowerShell Remove-Item command was rejected before it ran; no alternative deletion was attempted. **0 bytes reclaimed**; **431 retained paths, approximately 378.81 MiB**. Exact absolute paths are recorded in `.tmp/d7a/cleanup.json`. They cover `.tmp/d7a/mutants-copied`, `mypy-cache`, `mypy-preflight`, `os-temp`, `ruff-cache`, eight scratch scripts/baseline files and 418 owned `.tmp/tests/<digest>-<uuid>` fixture trees. PM must remove these when policy permits, retaining only the cited small reports.
- Branch: codex/d7a-knowledge-20261002, base/current HEAD 30ff5cb. No commit or push performed; no broad git status used. No runtime bytes changed after the final focused run. The tracked migration golden gained only a base operation-hash assertion afterwards; its one-test delta and final lint/format checks passed.

## Attempt 2 (D7a)

### Task brief (2026-10-02)

- **Task name:** R2 D7a Attempt 2, PM-triaged fix list.
- **Responsible role:** implementer, Codex CLI, GPT-6.1 Sol, tier 2, attempt 2 of Sol pair.
- **Task difficulty and assigned model:** moderately hard, high-risk evidence/transaction fixes.
- **Reasoning effort and reason:** high; enforce graph and immutable snapshot authority.
- **Preloaded skills:** repository config-audit and handoff-report (read this attempt).
- **Objective:** fix OPUS-D7A-01, SOL-D7A-01/02 and promoted API error notes.
- **Current status:** IMPLEMENTING.
- **What was already done:** read both independent reviews, Opus probes, specification, lean delivery rules, relevant implementation/tests and lessons; canonical interpreter/pip/source origins verified.
- **Scope and affected files:** existing knowledge_store.py, knowledge_api.py, knowledge_production.py; tracked knowledge API/index tests; requested documentation/task/status/plan. No new runtime module or model changes.
- **Expected output:** uncommitted candidate; chained SHA-256 manifest, serial focused/static checks, 3-6 targeted copied-source mutants, one-page handoff.
- **Acceptance criteria:** linked-loser resolution refuses 409 conflict_loser_referenced without any write; snapshot-scoped conflicts and inactive/version-stale selected evidence refuse new freezes; list staleness uses asset heads; cross-domain links/members return 422; key squat returns fixed 409.
- **Constraints and security cautions:** no secrets, installs, network, GPU/providers, runs edits, knowledge_runtime.py/frontend edits, commit/push or broad status. Canonical venv read-only; project-local temps; serial pytest/no -n.
- **What must not be repeated:** old reviewer probes superseded by regressions; Attempt 1 mutants except a changed target; full suite, capability audit, live qualification.

### Configuration impact

No settings or profiles change. Existing KnowledgeApiSettings.record_scan_limit (config.py; all twelve knowledge.api profiles) still bounds complete curation scans; ordinary listing remains truncated but resolves each returned region against its own authoritative head. Resolution reuses the store's bounded transactional graph read and existing link validators; no new concurrency/resource/lifecycle default. Freeze reads the asset/assertion scope from existing immutable snapshot document metadata and requires current active heads and matching nested asset version/hash. Fixed 409/422 codes are protocol-bound; fail-closed graph/evidence checks are safety-bound. Model/provider/path/device/GPU/dtype/RAM/inference/retry/deadline/cache/output/load-unload settings are unaffected: all work is existing CPU registry control flow.

### Detailed implementation plan

1. In knowledge_store._validate_graph_after_write, detect a resolved conflict in the proposed heads and validate its post-write active approved ordinary graph using validate_hierarchy_acyclic/validate_knowledge_links, inside BEGIN IMMEDIATE before inserts. Raise a typed store conflict; API maps it to redacted 409 conflict_loser_referenced. No cascade; PM decision pending user review.
2. In knowledge_production freeze, bind verified immutable snapshot documents to selected candidates, parse their existing asset metadata through ReferenceAsset, and use snapshot assertions for open-conflict and current-active checks. Refuse changed asset versions with a fixed code; preserve previously frozen replays. No model/ETag/hash change.
3. Reuse read_resource in record listings for region asset-head staleness; replace the region replay assertion with 409 idempotency_conflict. Add tracked API tests for truncated scan, key squat, both cross-domain errors and linked-loser atomic refusal; index/freeze tests cover both Opus scenarios, historical assertion scope in both directions and asset/assertion lifecycle/version drift.
4. Run focused knowledge files plus evidence scopes serially, then the five prescribed static gates, once per final bytes. Run 3-6 new-line mutants serially on an origin-asserted copy with explicit pytest pythonpath. Superseded reviewer suites and unrelated old mutants are not_run.
5. Self-review all dimensions and audit rows; update requested docs once, explain schema-4 backup/rollback and dashboard overflow, delete only owned scratch, write full changed-tracked-file manifest chained to Attempt 1 and concise handoff. PM owns independent delta review/integration.


### Completion report

- **Work completed:** all PM-triaged fixes in existing knowledge_store.py, knowledge_api.py and knowledge_production.py; 17 tracked regression cases in test_knowledge_api.py/test_knowledge_index.py; requested knowledge-platform/implementation notes and task/plan/status updates. Resolution validates the post-write active graph inside BEGIN IMMEDIATE before inserts, protecting against concurrent head changes or new dependants without a second link-rule implementation. Fixed redacted 409 `conflict_loser_referenced`; no cascade. Freeze binds immutable snapshot document metadata through ReferenceAsset, verifies asset ID/version/hash, uses snapshot-scoped assertions for conflicts, and refuses inactive or version-stale evidence with 409 `evidence_not_current`. Open-conflict refusal takes precedence. No model, ETag/hash algorithm, new module, profile or protected-path change.
- **Result and evidence:** 352 passed, 6 Windows symlink skips, one existing Starlette deprecation warning (99.20s); required flake8/Ruff/format and both mypy platforms passed. Six new-line mutants killed serially with preflight and autouse copied-origin assertions. Logs, check-results.json, mutation-results.json and self-review-invariants.json under `.tmp/d7a2/`; final handoff `.tmp/d7a2-final.md`. No source/test bytes changed after the final focused/static runs.
- **Important changes and reasons:** loser-reference refusal remains a **PM decision pending user review**, with cascade as the alternative. The freeze assertion scope comes from existing immutable document searchable_text, preserving models and hashes. A changed asset version gets `evidence_not_current` even when its new assertion conflict is unrelated to the historical candidate; it never gets a false `open_conflict`. Snapshot conflict checks include non-primary assertions. The current-head listing uses the direct resource-read path, avoiding truncated dependency scans. Cross-domain member/link behavior was already correct and is now tracked at the API.
- **Problems, risks and remaining work:** fresh independent delta review/PM integration remain required; this is scoped CPU/unit/mock evidence, not live/release acceptance. Scratch deletion was rejected before execution by policy. 0 bytes reclaimed; 254 retained targets, 205761839 bytes (approximately 196.23 MiB), exact paths in `.tmp/d7a2/cleanup.json`. Only Attempt 2-owned scratch was targeted; prior evidence/probes/manifests were preserved. PM cleanup when permitted remains pending. No commit/push; current branch/base unchanged.

### Fix-by-fix regression evidence

| Fix | Tracked tests (all included in focused final run) |
|---|---|
| OPUS-D7A-01, linked losers and subsequent rebuild | test_linked_loser_resolution_refuses_atomically_and_index_still_builds [assertion-2, asset-1]; test_selected_assertion_resolution_refuses_and_new_freeze_is_blocked |
| OPUS-D7A-01 freeze-side current evidence | test_freeze_refuses_inactive_or_changed_selected_evidence [asset-1, assertion-1, assertion-2, version, hash, removed-snapshot-assertion]; frozen replay preserved |
| SOL-D7A-01 snapshot scope, both directions | test_freeze_conflicts_use_snapshot_assertions_in_both_directions [False/True x remove/add]; removed historical assertion conflicts refuse; added current assertion never falsely reports open_conflict; unchanged-snapshot add control freezes |
| SOL-D7A-02, truncated listing | test_region_list_staleness_uses_asset_head_outside_scan; non-default scan 7 with 11 heads; direct/list agree and dashboard returns 503 |
| Promoted cross-domain notes | test_cross_domain_conflict_members_return_422_without_write; test_cross_domain_region_links_return_422_without_write; redaction and unchanged heads/audit |
| Region create key squat | test_region_create_key_squat_returns_fixed_409_without_write; 409 idempotency_conflict, redaction, unchanged heads/audit |

### Exact checks and development record

All Python commands used `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` read-only. Preflight asserted interpreter, pip and source origins; self-review reasserted all three runtime module origins. Environment: `PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TMP=TEMP=TMPDIR=<worktree>/.tmp/d7a2/os-temp`; Ruff/mypy caches under `.tmp/d7a2`. Pytest was serial, no `-n`, no cacheprovider, distinct basetemps.

- Final focused command: `python -m pytest tests/unit/test_knowledge_api.py tests/unit/test_knowledge_contracts.py tests/unit/test_knowledge_store.py tests/unit/test_knowledge_import.py tests/unit/test_knowledge_index.py tests/unit/test_knowledge_runtime.py tests/unit/test_knowledge_server.py tests/unit/test_evidence_hash_scopes.py -p no:cacheprovider --basetemp=.tmp/d7a2/pytest-focused-final -q` -> 352 passed, 6 skipped.
- `python -m flake8 src tests` -> exit 0; `python -m ruff check src tests scripts` -> exit 0; `python -m ruff format --check src tests scripts` -> exit 0 (378 files formatted).
- `python -m mypy --platform win32 src` and `python -m mypy --platform linux src` -> exit 0, 153 source files each. Linux type analysis does not imply Linux execution.
- `python .tmp/d7a2/mutations.py` -> exit 0, 6/6 killed. Each copied test command includes `-p no:cacheprovider -o pythonpath=<copy>/src --basetemp=<copy>/.tmp/<M-id>`, one focused node, no parallel workers. Exact argv, original/mutated hashes and origin assertions are in mutation-results.json.
- `python .tmp/d7a2/invariants.py` and `git diff --check` -> pass. 21 legacy contract classes and 7 existing Pydantic models in touched modules are AST-identical to base; no new runtime module; AGENTS/CLAUDE and applicable parent rules are identical; knowledge_runtime/frontend unchanged.

Development failures are retained in new-regressions.log: initial 13 passed/4 failed because test fixture payload changes reused a nested asset version, violating the unchanged revision contract. Corrected fixtures passed the 10 affected freeze cases (corrected-regressions.log); the final suite includes all 17 new cases. Shell wrapper parameter binding initially rejected `-m` before pytest launched; corrected the wrapper without changing runtime behavior. No old model gate was weakened. Existing Pydantic model_validate and SQLite transaction APIs are reused with their existing repository contracts; no new third-party function, dependency, dtype/device or lifecycle behavior is introduced.

### Configuration audit delta

No configuration field/profile/default changed. Attempt 1 audit rows remain covered by the focused suite, and all twelve profile bytes match the previous manifest. Every changed behavior and retained literal below has explicit classification; no hidden operational value or ignored setting remains.

| Operational value or behavior | Configuration path/source | Validation | Example/profile | Non-default override or failure test | Retained-literal classification |
|---|---|---|---|---|---|
| Post-resolution active graph; refuse without cascade | Existing store graph validation; no user setting | Under BEGIN IMMEDIATE, reuse index active-approved ordinary graph + hierarchy/link validators before inserts | All enabled conflict profiles, unchanged | linked_loser_resolution (assertion and asset), selected_assertion_resolution; existing successful unlinked resolution | safety-bound |
| Snapshot assertion scope and current active evidence | Existing immutable snapshot documents and candidate pins; no user setting | ReferenceAsset validates frozen metadata; identity/version/hash agreement; active approved asset and assertions; idempotent frozen replay before guards | Existing knowledge profiles, unchanged | snapshot_assertions_in_both_directions; inactive_or_changed_selected_evidence; selected_assertion_resolution | safety-bound |
| Existing bounded scan and region head lookup | KnowledgeApiSettings.record_scan_limit; store max_read_records (config.py) | Complete curation/freeze scan refuses overflow; listing metadata reads authoritative asset head outside its truncated scan | All twelve knowledge.api profiles, unchanged | region_list_staleness_uses_asset_head_outside_scan (7 vs 11); existing complete-scan/config failure tests | configurable |
| Redacted 409/422 refusals and frozen document asset key | Existing knowledge-v1/curator protocol; no user setting | Fixed conflict_loser_referenced/evidence_not_current/idempotency_conflict/open_conflict; existing cross-domain 422 codes; metadata key `asset` | Versioned protocol; no profile setting | all 17 regressions; key squat and cross-domain redaction/no-write tests | protocol-bound |
| Listing staleness and replay-kind check | Existing resource/create authority; no new default | Reuse read_resource; reject wrong-kind first revision before accessing its payload | Existing region profiles, unchanged | region_list_staleness_uses_asset_head_outside_scan; region_create_key_squat_returns_fixed_409_without_write | safety-bound |
| Lifecycle/kind/review enum comparisons | Existing immutable knowledge-v1 schemas | ACTIVE/APPROVED ordinary records; exclude asset_region/conflict as index does | Wire constants, no profile setting | linked-loser refusal and inactive-evidence cases; unchanged index-filter regression | protocol-bound |

Fixture numbers/paths and mutant alterations are test-only. No new artifact-bound value, model/provider/endpoint/path/device/GPU/dtype/RAM/VRAM/inference/concurrency/retry/deadline/cache/output/lifecycle setting exists. Retained 409, strings and JSON keys are protocol-bound; the transaction/head/snapshot conditions are safety-bound. Existing configurable scan/resource bounds remain unchanged and exercised; no literal is unclassified.

### Targeted mutant delta

| ID | New-line mutation | Focused regression | Result |
|---|---|---|---|
| M01_active_graph | Skip post-resolution active link validation | linked_loser_resolution [assertion-2] | killed |
| M02_snapshot_scope | Omit frozen assertion IDs from conflict scope | snapshot_assertions_in_both_directions [True-remove] | killed |
| M03_inactive_assertion | Ignore selected assertion lifecycle | inactive_or_changed_selected_evidence [assertion-2] | killed |
| M04_asset_version | Ignore selected asset version drift | inactive_or_changed_selected_evidence [version] | killed |
| M05_region_head | Render region without authoritative head | region_list_staleness_uses_asset_head_outside_scan | killed |
| M06_key_squat | Skip replay-kind refusal | region_create_key_squat_returns_fixed_409_without_write | killed |

Attempt 1 M01-M10 replays are not_run: their exact targets were not changed by Attempt 2; the changed snapshot/current-evidence guards have dedicated new mutants. Earlier whole-suite/broad mutant runners are not_run. Opus test_opus_probes.py and Sol reviewer probe suites are **superseded, not_run**: the reproduced defects now have tracked regressions. Mutants verify sensitivity only and do not replace regression tests.

### Single-pass self-review

| Dimension | Evidence and outcome |
|---|---|
| Correctness/acceptance | Every PM fix mapped above, including both Opus scenarios, asset loser, primary/secondary assertions, both snapshot directions and success controls; pass |
| Edge/failure/atomicity | Store validates before inserts inside transaction; fixed no-payload 409/422; heads/audit unchanged on refusal; existing rollback/pins/replay tests pass |
| Security/secrets | Auth/ETag/idempotency unchanged; no secrets/network/install/provider/GPU/runs access; redacted refusal tests pass |
| Evidence binding/compatibility | Immutable snapshot metadata verified against candidate; frozen replays survive drift; AST model invariants and evidence scopes pass; no hash algorithm change/rebinding |
| Configuration | Every delta row classified and covered; profile/config bytes unchanged; no new default/resource budget |
| Lifecycle/cleanup | Existing owned-thread drain preserved; services closed in finally/context managers; no development servers started; cleanup command rejected before execution, exact retained inventory recorded |
| Tests/platforms | Serial 352-pass focused suite, six targeted copied mutants, lint/format and both type platforms pass; real Linux/live/quality/performance not_run |
| Docs/maintainability | Existing modules, no new dependency/model; docs cover PM-pending refusal/cascade, snapshot gates, dashboard 503, draft dismissal and backup/rollback; no contradictory delivery claim |

### Handoff

- **Current status:** REVIEWING; all scoped fixes/checks complete, uncommitted candidate for fresh delta review; cleanup policy-blocked.
- **What was already done:** 17 tracked regression cases, full required focused/static checks, six copied mutants, single-pass self-review and Configuration audit delta; requested docs updated; chained manifest and concise handoff.
- **What the next agent must do:** verify manifest; fresh Sol 6.1 and Opus 5.5 delta review of triaged fixes/new lines; PM remove inventoried scratch when allowed, review the pending loser policy with user, integrate and schedule D7b/requalification separately.
- **What must not be repeated:** old Opus/Sol probe suites, unaffected Attempt 1 mutants, broad/full worktree suite, capability audit, live calls, secret inspection or stale evidence rebinding. Commit/push remains forbidden here.
- **not_run:** full suite (PM integration only); Linux CPU execution (Windows host); network/GPU/cloud/provider/loopback qualification and quality/performance (forbidden/out of scope); SPA/Vitest/Playwright/D7b (separate task); independent Attempt 2 agent reviews (PM next step); commit/push (explicitly forbidden). Six Windows symlink cases are skipped, not inferred Linux passes.

## Attempt 3 (D7a)

### Task brief (2026-10-02)

- **Task name:** R2 D7a Attempt 3, PM-triaged fix list from the Attempt 2 delta reviews.
- **Responsible role:** implementer, Claude Code, Sonnet 5.5 (`claude-sonnet-5-5`), tier 2 attempt 3 (the two GPT-6.1 Sol attempts are spent).
- **Task difficulty and assigned model:** moderately hard, high-risk store/evidence fix. Effort high, because the check sits in the transaction that guards durable records.
- **Preloaded skills:** `config-audit` and `handoff-report`.
- **Objective:** fix OPUS-D7A2-01 (P2 regression), SOL-D7A2-01 (P3 latent) and record the `decide_review` gap as a residual.
- **Current status:** REVIEWING (see Handoff).
- **Scope and affected files:** existing `knowledge_store.py`, `knowledge_api.py`, `knowledge_production.py`; `tests/unit/test_knowledge_api.py` and `tests/unit/test_knowledge_index.py`; `docs/knowledge-platform.md`, `implementation-notes.md` and this file. No new module; `knowledge_runtime.py`, `frontend/`, profiles and `config.py` untouched.
- **Acceptance criteria:** an unlinked loser in a valid graph resolves with 200; a graph already invalid before the write refuses 409 `active_graph_invalid` with no write; a linked loser in a valid graph still refuses 409 `conflict_loser_referenced`; a freeze refuses 409 `evidence_not_current` when a selected asset's assertion differs in nested version or content from the snapshot copy.
- **Constraints and security cautions:** as Attempt 2. Serial pytest, canonical venv read-only, project-local temps, no secrets, network, GPU, provider calls, commit or push.
- **What must not be repeated:** Attempt 1 and Attempt 2 mutants, the Opus and Sol probe suites (now tracked regressions), full suite, capability audit, live qualification.

### Configuration impact

None. No setting, schema field, profile or default changes: `src/image_correction/config.py` and all twelve `knowledge.api` profiles are byte-identical to Attempt 2. The two new refusal codes and the extra snapshot comparison are protocol-bound and safety-bound behavior on existing CPU registry control flow. No model, provider, path, device, GPU, dtype, RAM or VRAM, concurrency, retry, deadline, cache, output or load/unload setting is affected.

### Implementation plan and result

1. `knowledge_store._validate_graph_after_write` keeps the pre-write head set, then for a resolved conflict validates the active approved ordinary-record graph twice with one new module-level helper, `_active_graph_valid` (same filter and same `validate_hierarchy_acyclic` and `validate_knowledge_links` as the index; no divergent copy). Pre-write invalid raises the new `KnowledgeActiveGraphInvalidError`; pre-write valid and post-write invalid raises the unchanged `KnowledgeLoserReferencedError`. Both subclass `KnowledgeConflictError` and are independent classes, and both raise before any insert inside `BEGIN IMMEDIATE`.
2. `knowledge_api` maps `KnowledgeActiveGraphInvalidError` to fixed 409 `active_graph_invalid`, placed before the loser mapping and the generic `conflict_stale` mapping.
3. `knowledge_production.freeze_bundle` also keeps, per selected candidate, the assertion mapping from the verified immutable snapshot document (`evidence[*].assertion`, keyed by `assertion_id`). Each current assertion record is compared (JSON-normalized `model_dump(mode="python")` through `canonical_json_bytes`) with the snapshot copy, and a missing entry or any difference refuses with the existing fixed 409 `evidence_not_current`. The idempotent-replay path before the guards is unchanged.
4. `docs/knowledge-platform.md` documents both codes, states that both are a PM decision pending user review, and adds the assertion comparison. `implementation-notes.md` records the decision and the `decide_review` residual.

### Fix-by-fix regression evidence

| Fix | Tracked tests (all in the focused final run) |
|---|---|
| OPUS-D7A2-01, unlinked loser in a valid graph still resolves (200, loser superseded) | `test_unlinked_loser_resolution_depends_on_prewrite_active_graph[False]` (the control; the Opus probe `[False]`) |
| OPUS-D7A2-01, graph already invalid refuses 409 `active_graph_invalid`, fixed body, heads and audit unchanged, loser still active | `test_unlinked_loser_resolution_depends_on_prewrite_active_graph[True]` (the Opus probe `[True]`: asset approved through the API with draft policy records) |
| Linked loser still 409 `conflict_loser_referenced` (unchanged behavior, still covered) | `test_linked_loser_resolution_refuses_atomically_and_index_still_builds[assertion-2, asset-1]`; `test_selected_assertion_resolution_refuses_and_new_freeze_is_blocked` |
| SOL-D7A2-01, active assertion revised after the snapshot, seeded directly through the store | `test_freeze_refuses_active_assertion_revised_after_snapshot[content or version x assertion-1 or assertion-2]`: 409 `evidence_not_current`, no operation file, exact replay of the earlier freeze preserved |

### Exact checks

All Python used `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` read-only. Source origin was asserted (`knowledge_store.__file__` under the worktree `src`, `sys.prefix` the canonical `.venv`). Environment: `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TMP=TEMP=TMPDIR=<worktree>\.tmp\d7a3\os-temp`, `MYPY_CACHE_DIR` under `.tmp/d7a3`. Pytest was serial, with `-p no:cacheprovider`, a unique `--basetemp`, no `-n`.

- Focused, once on the frozen bytes: `python -m pytest tests/unit/test_knowledge_api.py tests/unit/test_knowledge_index.py tests/unit/test_evidence_hash_scopes.py -p no:cacheprovider --basetemp=.tmp/d7a3/pytest-focused-final -q` -> **205 passed, 2 skipped** (93.62 s), one existing Starlette deprecation warning; log `.tmp/d7a3/focused-final.log`. The two skips are Windows directory-symlink cases.
- `python -m flake8 src tests` -> exit 0. `python -m ruff check src tests scripts` -> exit 0. `python -m ruff format --check src tests scripts` -> exit 0 (378 files formatted).
- `python -m mypy --platform win32 src` and `--platform linux src` -> exit 0, 153 source files each. Linux type analysis does not imply Linux execution.
- `git diff --check` -> exit 0 (only the repository's existing CRLF warnings on Markdown files). The three runtime modules and two test modules have LF only; the Markdown files keep their existing CRLF without mixed endings.

Development record: the first run of the new API test failed on my own fixture, calling `store.list_current(64)` against the helper store's read bound of 17; I changed it to 17. The four freeze cases passed on their first run. No gate was weakened.

### Configuration audit delta

No configuration field, profile or default changed, so there are no new configurable rows. Every changed behavior has a classification and a failing-on-removal test.

| Operational value or behavior | Configuration path/source | Validation | Example/profile | Non-default override or failure test | Retained-literal classification |
|---|---|---|---|---|---|
| Pre-write versus post-write active-graph comparison; `active_graph_invalid` refusal | Existing store graph validation; no user setting | Same filter and validators as the index, before any insert inside `BEGIN IMMEDIATE`; existing `max_read_records` bound on the graph read | All enabled conflict profiles, unchanged | `test_unlinked_loser_resolution_depends_on_prewrite_active_graph[True]` and `[False]`; M01, M02, M05 | safety-bound |
| Fixed 409 code `active_graph_invalid` and its fixed message | Versioned curator protocol; no user setting | Fixed string, no payload content, `from None` | Versioned protocol, no profile setting | Same test asserts code and exact message; M03 | protocol-bound |
| Snapshot assertion comparison for new freezes | Existing immutable snapshot document and `canonical_json_bytes`; no user setting | Exact JSON equality with the current assertion record; missing entry refuses; fixed `evidence_not_current` | Existing knowledge profiles, unchanged | `test_freeze_refuses_active_assertion_revised_after_snapshot` (four cases); M04 | safety-bound |
| Existing bounded scan (`record_scan_limit`) and store `max_read_records` | `knowledge.api.record_scan_limit`, `knowledge.store` limits | Unchanged; the freeze reuses its complete scan | All twelve profiles, unchanged | Existing tests, not re-run beyond the focused suite | configurable |

Test fixture strings and mutant alterations are test-only. No literal is unclassified, and no hidden material default, ignored setting or new resource budget exists.

### Targeted mutants (copied tree, origin asserted)

Five mutants on the changed lines, run serially on `.tmp/d7a3/mutants-copied` with `-p no:cacheprovider -o pythonpath=<copy>/src`, a child preflight and an autouse fixture that asserts all three copied module origins, one focused test each, no parallel workers. Runner `.tmp/d7a3/mutations.py`; results `.tmp/d7a3/mutation-results.json` (original and mutant hashes, exact argv) and logs `M01` to `M05` in `.tmp/d7a3/`.

| ID | Mutation | Focused test | Result |
|---|---|---|---|
| M01_skip_prewrite_check | `if False and not _active_graph_valid(before_records)` | `..._depends_on_prewrite_active_graph[True]` | killed |
| M02_prewrite_uses_postwrite_graph | pre-write check evaluates the post-write graph | `test_linked_loser_resolution_refuses_atomically_and_index_still_builds[assertion-2]` | killed |
| M03_unmapped_invalid_graph | drop the API mapping of `KnowledgeActiveGraphInvalidError` | `..._depends_on_prewrite_active_graph[True]` | killed |
| M04_ignore_assertion_revision | compare the current assertion with itself, not the snapshot copy | `test_freeze_refuses_active_assertion_revised_after_snapshot` | killed |
| M05_swallow_invalid_graph | helper returns `True` on `ValueError` | `..._depends_on_prewrite_active_graph[True]` | killed |

Attempt 1 M01-M10 and Attempt 2 M01-M06 replays: **not_run**, unchanged targets (the Attempt 2 graph-check target changed and is covered by M01, M02 and M05 here). The Opus and Sol probe suites: **not_run**, superseded by the tracked regressions above.

### Single-pass self-review

| Dimension | Evidence and outcome |
|---|---|
| Correctness and acceptance | All four acceptance criteria map to tracked tests; the unchanged linked-loser tests still pass. Pass. |
| Edge and failure paths | Pre-invalid precedence over post-invalid; a graph invalid for an unrelated reason no longer produces a false loser message; missing snapshot assertion entry refuses; error bodies fixed and `from None`. The two exception classes are siblings, so neither mapping can shadow the other. Pass. |
| Security and secrets | No credential access; authorization, ETag and idempotency unchanged; no payload text in either refusal. Pass. |
| Evidence binding | No model, ETag, hash or scope change; no new module; frozen replays still return before the new guard. Pass. |
| Configuration | Task Configuration impact is None with a reason; the audit delta above has no unclassified row. Pass. |
| Lifecycle and cleanup | No server, worker or subprocess left; scratch deleted (see Handoff). Pass. |
| Tests and platforms | Serial focused run, five copied mutants, lint, format and both mypy platforms. Linux execution not_run. |
| Docs | `docs/knowledge-platform.md` lines 86 and 92 match the code; `implementation-notes.md` records the PM-pending decision and the residual. Pass. |

### Residual for the PM (recorded, not fixed)

`decide_review` (`src/image_correction/knowledge_api.py`, about lines 1200-1244) approves a pending record without checking that the records it links to are active. That is how an invalid active graph arises, for example an asset approved while its applicability, transfer or rights records are still draft, or one of them rejected later. The code is unchanged by D7a, so the gap is out of this scope. It needs its own decision on whether approval should refuse a record with non-active links. Until then, such a store can only resolve conflicts after the invalid records are repaired, and `active_graph_invalid` says so honestly.

### Handoff

- **Current status:** REVIEWING. All three fixes are in, one uncommitted candidate, awaiting a fresh delta review.
- **What was already done:** both fix-list code items with tracked tests, five copied-tree mutants, serial focused/static checks, docs once, the residual recorded in this file and in `implementation-notes.md`, scratch deleted, chained manifest at `.tmp/d7a3/candidate-manifest.json`.
- **What the next agent must do:** verify the manifest chain; a fresh delta review limited to the changed lines in `knowledge_store.py` (`_validate_graph_after_write`, `_active_graph_valid`), `knowledge_api.py` (the resolution mapping), `knowledge_production.py` (the assertion comparison) and the three new tests. Per section 13, P0-P2 fixes need two reviewers (Sol 6.1 cross-family, plus a fresh Opus 5.5 for this high-risk code). PM then takes the loser and graph policy to the user, decides the `decide_review` follow-up, cleans older reviewer scratch, integrates, and schedules D7b and requalification separately.
- **What must not be repeated:** the Opus and Sol Attempt 2 probes, Attempt 1 and 2 mutants, the whole focused suite on unchanged bytes, full worktree suite, static checks without suspicion, live calls, secret inspection, commit or push.
- **not_run:** full suite (PM integration only); Linux execution; network, GPU, cloud and provider work, quality and performance; SPA, D7b; independent Attempt 3 agent reviews (PM next step); commit and push. Two Windows symlink cases are skipped in the focused run, not inferred Linux passes.

## P3 follow-up (N1)

### Task brief (2026-10-02)

- **Task name:** R2 D7a P3 follow-up, repair path for an invalid active knowledge graph (finding OPUS-D7A3-N1, reproduced by Opus 5.5).
- **Responsible role:** implementer, Claude Code, Sonnet 5.5 (`claude-sonnet-5-5`), agent `sonnet-implementer-high`, preloaded skills `config-audit` and `handoff-report`. Difficulty medium; effort high because the check sits in the transaction that guards durable records. A P3 follow-up after Attempt 3, which both reviewers found READY. It is not a failed attempt.
- **Objective (PM decision pending user review, conservative and reversible):** (a) conflict resolution may repair an invalid active graph; (b) `decide_review` refuses to approve a record whose links cannot resolve.
- **Current status:** REVIEWING (see Handoff).
- **Scope:** `knowledge_store.py`, `knowledge_api.py`, `knowledge_contracts.py` (one optional keyword on an existing validator, no new module), `tests/unit/test_knowledge_api.py`, `tests/unit/test_knowledge_contracts.py`, `docs/knowledge-platform.md`, `implementation-notes.md` and this file. `knowledge_runtime.py`, `frontend/`, `configs/dev.yaml`, `config.py` and every profile are untouched.

### Configuration impact

None. No setting, schema field, profile or default changes. The approval check reuses the existing `knowledge.api.record_scan_limit` (`KnowledgeApiSettings` in `src/image_correction/config.py`, declared in every `knowledge.api` profile). No model, provider, path, device, GPU, dtype, RAM or VRAM, worker or concurrency limit, retry, deadline, cache, output or load/unload setting is affected. The new 409 code and messages are protocol-bound.

### Implementation and result

1. `knowledge_store._validate_graph_after_write` computes the active-graph validity before and after the write once each, with the unchanged `_active_graph_valid`, inside the same `BEGIN IMMEDIATE` transaction and before any insert. Valid to invalid raises `KnowledgeLoserReferencedError` (409 `conflict_loser_referenced`, unchanged). Invalid to invalid raises `KnowledgeActiveGraphInvalidError` (409 `active_graph_invalid`; message reworded to "invalid and this resolution would not repair it"). Invalid to valid is allowed, which is the API repair path.
2. `knowledge_api.decide_review` runs under the existing `curation_lock`. When approving, it reads the complete head scan (`record_scan_limit`, `require_complete=True`) and calls `_approval_links_resolve`: the approved record's own links are validated with `validate_knowledge_links(context, subjects=(candidate,))` against ACTIVE and DRAFT heads only. Failure raises fixed 409 `review_links_unresolved`, with nothing written.
3. `knowledge_contracts.validate_knowledge_links` gained the keyword-only `subjects` (default: all records, so every existing caller is unchanged). Subjects are validated, links resolve against `records`.
4. Docs: `docs/knowledge-platform.md` (the "repair the invalid active records first" advice is replaced; both rules, the offline repair note and the PM-pending label), `implementation-notes.md` (residual entry replaced, N1 section with the deviation).

**Deviation from the brief, found by reasoning about the code.** Refusing links to "records that are not active" would make an asset and its applicability and transfer-policy records unapprovable: the asset requires its applicability and transfer records, and each of those requires the asset as its subject, so under that rule neither can go first, and public imports are drafts with `decide_review` as the only route to active. The implemented rule therefore refuses only targets that cannot become active (missing, rejected, superseded, withdrawn, wrong kind or cross-domain) and accepts draft and pending-review targets. The cost: approving an asset before its draft policy records is still allowed, and rejecting a record that an approved record links to is still allowed. Both leave an invalid graph that the index refuses to build, and (a) now repairs it. The PM can tighten this only together with an atomic multi-record approval, which does not exist. The decision is recorded as pending user review.

### Fix-by-fix regression evidence

| Rule | Tracked tests (all passed in the focused run, plus the scan test run alone) |
|---|---|
| (a) invalid to valid repairs (the converted Opus probe: asset approved with draft policy, `app-1` rejected, conflict on `asset-1`, supersession with the other member as winner) | `test_resolution_that_repairs_an_invalid_active_graph_is_allowed`: 200 `resolved`, `asset-1` superseded, the active graph is valid by the index validators, the index build fails on the graph before and reaches the "no indexable authoritative assets" stage afterwards (the seeded rights policy denies indexing) |
| (a) invalid to invalid still refuses, nothing written | `test_unlinked_loser_resolution_depends_on_prewrite_active_graph[True]` (heads and audit unchanged, fixed message) |
| (a) valid to invalid still refuses | `test_linked_loser_resolution_refuses_atomically_and_index_still_builds[assertion-2, asset-1]`, `test_selected_assertion_resolution_refuses_and_new_freeze_is_blocked`; control `..._prewrite_active_graph[False]` still resolves |
| (b) approval with an unresolvable link refuses, nothing written | `test_approval_refuses_a_link_to_a_rejected_record_without_writing` (409, fixed code and message, heads and audit unchanged, asset still pending) |
| (b) approval with live links still works, pair order included | `test_approval_still_succeeds_when_links_are_active_or_awaiting_review` (`app-1`, `transfer-1`, `rights-1`, then `asset-1`; the first two link to a draft asset), and the existing `_approve_asset_with_draft_dependencies` cases |
| (b) scan bound | `test_approval_scan_enforces_nondefault_api_bound` (`record_scan_limit=7` below the head count: 503 `store_capacity_exhausted`, nothing written) |
| `subjects` keyword | `test_link_validation_subjects_scope_the_check_to_their_own_links` |

### Exact checks

Canonical `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` read-only; `PYTHONPATH=<worktree>\src` (import origin printed and checked under the worktree), `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TMP=TEMP=TMPDIR=<worktree>\.tmp\d7a4\os-temp`, `MYPY_CACHE_DIR` under `.tmp/d7a4`. Pytest serial, `-p no:cacheprovider`, a unique `--basetemp`, no `-n`. Windows CPU, unit/mock_contract.

- Focused, once: `python -m pytest tests/unit/test_knowledge_api.py tests/unit/test_knowledge_index.py tests/unit/test_knowledge_contracts.py tests/unit/test_knowledge_store.py tests/unit/test_evidence_hash_scopes.py -p no:cacheprovider --basetemp=.tmp/d7a4/pt-focused -q` -> **274 passed, 4 skipped** (93.47 s); log `.tmp/d7a4/focused-final.log`. The four skips are Windows directory-symlink cases. That run preceded `test_approval_scan_enforces_nondefault_api_bound`, which I then ran alone with `-k approval` (3 passed, including the two approval tests above), after `ruff format` of the test file.
- `python -m flake8 src tests` exit 0; `python -m ruff check src tests scripts` exit 0; `python -m ruff format --check src tests scripts` exit 0 (378 files); the last format and flake8 rerun covered `tests/unit/test_knowledge_api.py` after the scan test was added.
- `python -m mypy --platform win32 src` and `--platform linux src` -> exit 0, 153 source files each, run before the scan test was added (test files are not in the mypy target). Linux type analysis does not imply Linux execution.
- `git diff --check` clean apart from the repository's existing CRLF warnings on Markdown files.

### Configuration audit delta

| Operational value or behavior | Configuration path/source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Allow invalid to valid, refuse valid to invalid and invalid to invalid | Store graph validation; no user setting | Same filter and validators as the index, both checks in the `BEGIN IMMEDIATE` transaction before any insert, existing `max_read_records` bound | All conflict profiles, unchanged | `test_resolution_that_repairs_an_invalid_active_graph_is_allowed`, `..._prewrite_active_graph[True]`, linked-loser tests; M01, M02 | safety-bound |
| Fixed message of `active_graph_invalid` | Versioned curator protocol | Fixed string, no payload content, `from None` | Protocol, no setting | `..._prewrite_active_graph[True]` asserts the exact message | protocol-bound |
| Approval link check: refuse unresolvable links, accept ACTIVE and DRAFT targets (`_LINKABLE_LIFECYCLES`) | Review route; no user setting | `validate_knowledge_links(..., subjects=)`, run under `curation_lock`, nothing written on refusal | All profiles with `knowledge.api`, unchanged | `test_approval_refuses_a_link_to_a_rejected_record_without_writing`, `test_approval_still_succeeds_when_links_are_active_or_awaiting_review`; M03, M04, M05 | safety-bound (PM decision pending user review) |
| Fixed code `review_links_unresolved` and its message | Versioned curator protocol | Fixed strings, no payload content | Protocol, no setting | The refusal test asserts code and exact message | protocol-bound |
| Approval head scan bound | `knowledge.api.record_scan_limit` (`KnowledgeApiSettings`) | Existing validation (at least the page size, positive); `require_complete=True` refuses when the head count exceeds it | All twelve profiles, unchanged | `test_approval_scan_enforces_nondefault_api_bound` (limit 7 against 8 heads) | configurable |
| `subjects` keyword of `validate_knowledge_links` | Internal validator signature | Keyword-only, default validates every record | Not applicable | `test_link_validation_subjects_scope_the_check_to_their_own_links`; M06 | protocol-bound |
| `curation_lock` around review decisions | Existing in-process lock; no setting | Serializes review decisions with the other curation writes | Unchanged | Not separately tested; reasoned (the lock closes the check-then-write race in one process) | safety-bound |

Test fixtures and mutant alterations are test-only. No literal is unclassified; no hidden material default, ignored setting or new resource budget exists.

### Targeted mutants (copied tree, origin asserted)

Six mutants on the changed lines, run serially in `.tmp/d7a4/mutants-copied` with `-p no:cacheprovider -o pythonpath=<copy>/src`, a child preflight, and an autouse fixture asserting the copied origins of `knowledge_api`, `knowledge_store` and `knowledge_contracts`; one focused test each, no parallel workers. Runner `.tmp/d7a4/mutations.py`; results `.tmp/d7a4/mutation-results.json` (original and mutant hashes, exact argv); logs `M01` to `M06` in `.tmp/d7a4/`.

| ID | Mutation | Focused test | Result |
|---|---|---|---|
| M01_repair_refused | invalid-before always refuses | `test_resolution_that_repairs_an_invalid_active_graph_is_allowed` | killed |
| M02_valid_to_invalid_allowed | drop the valid to invalid refusal | linked-loser `[assertion-2]` | killed |
| M03_approval_guard_skipped | `if False and body.state == "approved"` | `test_approval_refuses_a_link_to_a_rejected_record_without_writing` | killed |
| M04_rejected_target_counts_as_live | add REJECTED to the linkable lifecycles | same refusal test | killed |
| M05_draft_target_refused | only ACTIVE targets accepted | `test_approval_still_succeeds_when_links_are_active_or_awaiting_review` | killed |
| M06_subjects_ignored | `subjects` ignored by the validator | `test_link_validation_subjects_scope_the_check_to_their_own_links` | killed |

Earlier mutants and the Opus and Sol probe suites: **not_run**, superseded by tracked regressions (the Opus deadlock probe is now the first test above).

### Single-pass self-review

| Dimension | Evidence and outcome |
|---|---|
| Correctness and acceptance | Repair, both refusals and both approval outcomes map to tracked tests; existing linked-loser, region and review tests still pass. Pass. |
| Edge and failure paths | Invalid before and after refuses; an unlinked loser in a valid graph still resolves; unrelated broken records do not block an approval (only the approved record is validated); the 503 scan bound is covered; rejection is unguarded by design. Residual: a record rejected while an approved record links to it leaves the graph invalid until repaired. |
| Security and secrets | No credential access; authorization, ETag and idempotency unchanged; fixed refusal bodies with no payload text. Pass. |
| Evidence binding | No model, ETag, hash or schema change; no new module. A module change stales any qualification hash scope that includes the module (as D7a already did); I did not check which scopes include these three modules and did not rebind or edit any evidence. |
| Configuration | Impact None with a reason; audit delta has no unclassified row. Pass. |
| Lifecycle and cleanup | No server, worker or subprocess started; scratch deleted (see Handoff). Pass. |
| Concurrency | Review decisions now hold `curation_lock` during one head scan and one write, serializing them with the other curation writes in the process. Throughput cost is bounded by `record_scan_limit` and the single-process SQLite writer. No race test; the claim is reasoned. |
| Docs | `docs/knowledge-platform.md` and `implementation-notes.md` match the code and carry the PM-pending label. The frontend references none of the codes. Pass. |

### Handoff

- **Current status:** REVIEWING. Both rules are implemented as one uncommitted candidate, chained manifest at `.tmp/d7a4/candidate-manifest.json`.
- **What was already done:** (a) repair path and (b) approval link check with the deviation above, five new tracked tests plus the updated `active_graph_invalid` message assertion, six copied-tree mutants, one focused run, lint, format and both mypy platforms, docs once, scratch deleted.
- **What the next agent must do:** verify the manifest chain; one fresh cross-family review of the delta (`_validate_graph_after_write`, `decide_review`, `_approval_links_resolve`, the validator keyword and the tests); the PM then takes the deviation (draft and pending targets allowed) to the user, and integrates.
- **What must not be repeated:** the Opus deadlock probe, Attempt 1 to 3 mutants, the whole focused suite on unchanged bytes, the full suite in the worktree, live calls, secret inspection, commit or push.
- **not_run:** full suite (PM integration only); Linux execution; network, GPU, cloud and provider work; frontend; D7b; a race test for the lock; independent review of this follow-up (PM next step); commit and push.
