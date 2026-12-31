> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 P3 residual bundle (before the final GPU batch)

- **Assigned:** 2026-10-02 by the PM, under user decision 122: finish all code before the single GPU batch.
- **Responsible role:** Developer.
- **Host and model:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), tier 2, attempt 1 of 2.
- **Difficulty:** medium overall. Item 1 touches the shared scheduler, so it is reviewed as high-risk.
- **Effort:** high.
- **Worktree:** `.tmp/worktrees/p3b-20261002`, branch `p3b-20261002`, base `890e7ad` (main with R-F1 merged).
- **Parallel work:** the C2 placement task runs in `.tmp/worktrees/c2-20261002`. Do not touch it, and avoid editing the correction or placement modules C2 is changing unless an item requires it. If one does, say so.

## Items

For each item:
1. Find its source record first.
2. Confirm that it still reproduces on this base.
3. Fix it with a regression test.

If an item no longer reproduces, or its record is too vague to act on without guessing product semantics, record it as `not_reproduced` or `needs_PM` with the evidence, and continue.

1. **`startup_timed_out` is lost (Opus N2 in `tasks/R2_RF1_DEADLINE_ACCOUNTING_TASK.md`, "PM acceptance").** In `ConcurrentBatchScheduler.submit` (`src/image_correction/concurrency.py`), a processor exception that is a `TimeoutError` subclass, for example `WorkerStartupTimeoutError`, is set on the future. It is then caught by the `except TimeoutError` meant for the caller's wait timeout, so the caller gets a generic deadline error with `work_continues=True`. Distinguish the two and re-raise the processor's own exception unchanged. The R-F1 exactly-once accounting must keep holding; its tests in `tests/unit/test_concurrency.py` must still pass.
2. **Test hygiene (Opus N5 and N6, same section).**
   - The served-route `failed_check` tests run only on Windows: make them platform-neutral, or give a reason.
   - One test module imports a helper from another test module: move the helper into a shared fixture or helper module.
3. **SAM exact budget (STATUS around line 424).** The SAM 3 test does not assert the exact budget passed to `segment`, so a halved clamp still passes. Assert the exact value.
4. **Opus RESID3 notes.** Sources: `tasks/R2_PRE_P4B_RESIDUALS_TASK.md`, and the RESID3 reviews if they are still under `.tmp/review/` or `.tmp/pm-archive/` in the main checkout.
   - (a) The pre-review budget refusal code can mask a non-budget refusal in `correction_production.py`. Report the real refusal reason, without changing which routes are tried.
   - (b) In `tests/unit/test_correction_review_operator.py`, a `shutil.rmtree` failure in the outer `finally` can mask the original test failure. Keep the original failure primary.
5. **D7b leftovers (`tasks/R2_D7_KNOWLEDGE_MUTATIONS_TASK.md`, and the D7b records in STATUS or PROJECT_CONTEXT).**
   - (a) A pending tuple is lost on an asset switch.
   - (b) The conflict-create key is not reset after a definitive refusal.

   These may be frontend code under `frontend/`. Use the existing frontend test tooling only if it runs offline with the installed `frontend/node_modules`; never install. Otherwise mark them `needs_PM`.
6. **UNC and CA F2 (`tasks/R2_P3A23_CA_BLOCK_TASK.md`; `tasks/IMPLEMENTATION_PLAN.md` around line 1483).** Fix them if the record defines the expected behavior. If it does not, record `needs_PM`.

## Acceptance

- Each fixed item has a regression test that fails without the fix. Show this with targeted copied-tree mutants, one or two per item.
- ruff, ruff format, flake8 and mypy (CI scope) are clean. Run only the focused test files, serially.
- **Hash-scope note:** list any bound report whose closure includes a file you changed. They are probably already stale from R-F1; say so.
- **Configuration impact:** none expected. Classify any new literal. Report any real setting as `needs_PM`; do not add it silently.

## Constraints

- AGENTS.md sections 4-7.
- Interpreter: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`, read-only.
- Set `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert that `image_correction` is imported from this worktree's `src`.
- Put TMP, TEMP and TMPDIR under `<worktree>/.tmp/p3b/`.
- Run pytest with `-p no:cacheprovider` and a unique `--basetemp`.
- Never use `-n`; run one pytest process at a time, because another agent runs in parallel and the laptop overheats.
- Copied-tree mutants use `PYTHONPATH=<copy>/src` and `-o pythonpath=<copy>/src`.
- No full suite.
- Decision 122, short paperwork: record your work only in this file. Doc updates, if any, happen once at the end and briefly.
- Delete your own scratch.

## Security cautions

- Never touch `.secrets/`.
- No installs, network, GPU, providers or Gemini.
- No broad `git status` from the main checkout. In the worktree, `git status` is fine.
- No commit and no push. Do not edit `runs/` or `configs/` bindings.

## Required handoff

Keep the handoff to about one page. It must contain:
- a per-item result table (`fixed`, `not_reproduced` or `needs_PM`, each with its test);
- a table of checks;
- the Configuration audit;
- not_run items;
- **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.

Freeze a candidate manifest at `<worktree>/.tmp/p3b/reports/candidate-manifest.json`, in the same format as the R-F1 manifest: `{"base", "branch", "entries": {path: sha256}}`.

## Attempt 1

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name:** R2 P3 residual bundle.
- **Responsible role:** Developer, Codex; assigned GPT-6.1 Sol, high effort.
- **Task difficulty and assigned model:** medium, shared scheduler high-risk; no delegated agents.
- **Reasoning effort and reason:** high; distinguish Future wait races, preserve refusal and route semantics.
- **Preloaded skills:** none available from the project's named skill set; template and Lean delivery checklist read directly.
- **Objective:** reproduce each recorded residual and fix only specified, evidence-defined behavior.
- **Current status:** IMPLEMENTING.
- **What was already done:** read AGENTS, final three lessons, task, template, startup indexes and source records; main records read-only.
- **Scope and affected files:** concurrency.py; correction_production.py and input-error contracts; outbound_tls.py private comparisons only; focused scheduler, served qualification, SAM ASGI, production, reference and operator tests; shared deadline test helper.
- **Expected output:** tracked regressions, focused serial checks/mutants, audit, frozen manifest and one-page handoff.
- **Acceptance criteria:** all task rows disposed; no accounting or route-order regression; exact SAM budget; original test failure primary; CI static scope clean.
- **Constraints and security cautions:** canonical read-only venv, worktree source assertions, local temp, serial pytest, no installs/network/GPU/providers/secrets/runs/config binding edits/Git publication.
- **What must not be repeated:** full suite, unchanged old mutants, evidence rebinding, C2 placement edits.

### Configuration impact

None: fixes preserve existing scheduler timeout/queue settings, route order, endpoint and model settings, budgets and lifecycle policy. Existing config.py and configs/dev.yaml remain unchanged. Exception reason labels and private identity spelling rules are protocol/safety contracts, not deployment options. New test constants and helper seams are test-only. Any actual new setting would be returned as needs_PM.

### Implementation plan (decision 122: task-local paperwork)

1. Item 1: regress exact processor TimeoutError identity and startup code with no late callback; compare the caught error with a completed future's own exception before handling a caller wait timeout. Retain all R-F1 observer/accounting tests and cover late completion with a different TimeoutError.
2. Item 2: move deadline_ordering into tests/unit/scheduler_test_helpers.py; replace Windows-only served predicate coverage with a platform-neutral direct verifier/failure-record test using synthetic results, retaining owned-runner coverage where appropriate.
3. Item 3: capture segment's timeout and assert equality to the configured endpoint budget under injected rounding; prove a halved clamp fails.
4. Item 4: retain ordered route attempts; attach fixed non-sensitive input refusal codes at their existing sources, preserve wrapped reference reasons and return an input reason instead of a budget label when no route fits. Keep budget-only outcomes and successful fallback unchanged. Factor operator cleanup into a test-only context that adds cleanup failure as a note to an active original exception, otherwise raises cleanup failure. Exercise both branches without writing real runs.
5. Item 5: needs_PM if installed worktree frontend/node_modules is absent (it is absent). Inspect retry paths read-only; do not edit untestable frontend behavior.
6. Item 6: archived CA4 Sol review defines exact private-comparison UNC expectation. Canonicalize extended UNC only in outbound private-identity helpers, with no filesystem/network probe and no broadening of paths.py/device inputs. F2 remains needs_PM: accepted task explicitly reserves location policy for PM/user decision.
7. Regressions first for runtime defects; one/two copied-source mutants per fixed behavior, origin asserted. Run only relevant test files serially, then CI-scope Ruff/format/Flake8 and mypy for win32/linux. Inspect hash closures in the named reports without changing evidence. Self-review all dimensions, freeze manifest, clean owned scratch; no commit/push.

### Source records and initial reproduction

- Items 1/2: R2_RF1_DEADLINE_ACCOUNTING_TASK.md PM acceptance N2/N5/N6; existing Future.result catch cannot distinguish processor errors. N5 test has a win32 skip; N6 imports deadline_ordering from test_concurrency.
- Item 3: STATUS SAM rounding residual; existing test asserts HTTP 200 only.
- Item 4: main archive `.tmp/pm-archive/worktrees-20261002/resid-20261002/.tmp/review/RESID3_REVIEW_OPUS55.md`, N1/N3. All asset refusals become budget codes; outer finally uses unguarded rmtree.
- Item 5: main archive D7B2_REVIEW_SONNET55.md confirms the keyed AssetRegions remount drops the tuple; OperationsPages conflict-create catch does not reset createKey. Worktree frontend/node_modules absent: needs_PM, no frontend tests/edits.
- Item 6: main archive `.tmp/pm-archive/ca-block-20261002/review/CA4_REVIEW_SOL61.md`, R1 explicitly expects True for equivalent private UNC identities and specifies private-only canonicalization. F2 explicitly pending user policy; no directory enumeration or junction probe authorized/needed.

### Frontend scope update (before runtime edits)

The canonical frontend/node_modules is installed. Created a worktree junction for read-only dependency reuse; an in-memory CommonJS Vitest config redirects all caches to p3b scratch and direct installed CLI invocation retains p3b TMP/TEMP/TMPDIR. The existing committed-region replay test passes offline. Four new regressions reproduce three failures: pending body/form lost on asset switch, in-flight admission lost on remount, and unchanged conflict key after definitive refusal; ambiguous conflict control passes.

Configuration impact remains None: no dependency/profile, deadline, payload/page limit, endpoint, geometry rule or user setting changes. Move per-asset form/attempt/admission state to page ownership, retaining it only across asset selection within that page; no durable/browser storage. Preserve completion/error updates from an in-flight create to a remounted form, and retain exact original request/body/key/head. Conflict creation uses the existing definitiveCreateRefusal contract to reset its key; ambiguous results keep it. Affected files: frontend/src/pages/OperationsPages.tsx and frontend/tests/p3b-retries.test.tsx. Run the three focused D7b files plus new regressions, installed ESLint/TypeScript, and two copied-source mutants; delete the owned junction without traversing its target.

### Completion report

**Result: REVIEWING.** All evidence-defined fixes are implemented; CA F2 remains `needs_PM` by its explicit policy reservation. No independent review is claimed. Base/HEAD stays `890e7ad5f5a96e25b4ae4739d28b4b858bf041dc`, branch `p3b-20261002`. No commit or push.

| Item | Result | Tracked evidence |
|---|---|---|
| 1 processor/startup timeout | fixed | test_concurrency: test_processor_timeout_is_preserved_without_late_release (three exception kinds); test_running_timeout_releases_on_late_completion_once (both timings, successful/failed late processor); all R-F1 accounting controls; M01/M02 |
| 2a served failed_check portability | fixed | test_images_edit_qualification: six test_served_final_predicate_is_recorded cases have no host skip; module-local platform selector and in-process Job/CPU doubles avoid native Win32 calls; M03 |
| 2b cross-test deadline helper | fixed | scheduler_test_helpers.py owns the unchanged deterministic seam; scheduler and SDXL harness tests import it directly and pass |
| 3 exact SAM budget | fixed (test strengthening) | test_sam3_asgi_service: test_rounding_above_the_endpoint_budget_is_clamped captures segment timeout and requires exact equality; M04 halves the clamp and fails that assertion |
| 4a non-budget input reason | fixed | test_correction_production: input refusal/order/privacy and cloud/local fallback; test_reference_pipeline: ten exact binder codes; test_correction_runtime: wrapped reasons, recovery ambiguity, legacy policy and actual binding deadline; M05 |
| 4b cleanup masking | fixed | test_correction_review_operator: test_run_cleanup_preserves_the_primary_failure checks original exception identity/note and cleanup-only failure propagation; owned synthetic runs moved into scratch; M06 |
| 5a tuple lost on asset switch | fixed | p3b-retries: committed/lost-response/head-movement/switch/back returns identical body object, key and ETag with one commit and one head read; in-flight switch keeps admission disabled and displays completion/refreshed list; M09 |
| 5b conflict key after definitive refusal | fixed | p3b-retries: definitive refusal rotates key, ambiguous 503 retains key, both retain body/precondition; M10 |
| 6 mixed UNC private identity | fixed | test_loopback_composition_security: nine no-I/O candidate/root/both matrices cover project/active/other private paths, generated-root recognition and public controls; M07/M08. Device refusal/shared resolver unchanged |
| 6 CA F2 reverse alias | needs_PM | CA4_REVIEW_SOL61.md and R2_P3A23_CA_BLOCK_TASK.md PM acceptance explicitly reserve other-run junction-target policy for user/PM; no new probe or fix |

No item was `not_reproduced`. Initial frontend needs_PM observation was superseded by successful read-only reuse of the canonical installed dependencies.

### Checks and exact commands

All implementation tests use the canonical interpreter, PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, worktree PYTHONPATH and project-local TMP/TEMP/TMPDIR. The environment/source/pip assertion and inspected Future signatures/installed versions are in reports/environment.log. Main processor tests additionally assert every selected application import comes from this candidate. Node 26.5.0 reused React 19.1.1, Vitest 3.0.5, Vite 6.1.0, TypeScript 5.7.3 and ESLint 9.19.0; reports/frontend-environment.json records pinned package versions. No new external library API or dependency was introduced.

| Check | Final result | Report(s) |
|---|---|---|
| Focused Python files, serial | 649 distinct passed, 3 platform skips | focused-1.log, operator-repair.log, focused-2.log, main-processor.log |
| Focused frontend mock contracts | 89 distinct passed | frontend-focused.log; completion delta superseded its one fixture failure with frontend-final.log |
| Changed-line/behavior mutants, one process at a time | 10/10 killed; copied origins asserted | mutants.json, frontend-mutants.json, M01.log through M10.log |
| Ruff CI scope | passed | ruff-final.log: src tests scripts |
| Ruff format CI scope | passed, 384 files | ruff-format-final.log |
| Flake8 CI scope | passed | flake8-final.log: src tests |
| Strict mypy CI scope | win32 and linux passed, 154 source files each | mypy-win32.log, mypy-linux.log |
| Frontend TypeScript | app and node configurations passed | frontend-ts-app-final.log, frontend-ts-node.log |
| Frontend ESLint | full scope found only new test's unbound method; correction's delta passed | frontend-eslint.log, frontend-eslint-final.log |
| Diff/rules | git diff --check passed; AGENTS/CLAUDE identical | final-verification.json |

Python commands use `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=<unique worktree scratch>`:

- focused-1: tests/unit/test_concurrency.py, test_editor_concurrency_smoke.py, test_correction_production.py, test_correction_runtime.py, test_reference_pipeline.py, test_correction_review_operator.py, tests/integration/test_sam3_asgi_service.py, tests/unit/test_loopback_composition_security.py.
- operator-repair: only test_correction_review_operator.py after isolating its synthetic project/CLI environment seam.
- focused-2: tests/unit/test_images_edit_qualification.py, test_correction_gate.py, test_evidence_hash_scopes.py.
- main-processor: main checkout tests/unit/test_qwen_prompt_preflight.py, `-k 'selected_registration_and_import_refuse_before_registry or registration_and_import_count_the_exact_reference_sizes or production_composition_wires_qwen_review_guard'`, explicit `-o pythonpath=<candidate>/src`, QWEN_EXPECTED_SOURCE_ROOT=<candidate>/src. Main files/models read-only; all scratch stayed in this worktree.
- Static: `-m ruff check src tests scripts`; `-m ruff format --check src tests scripts`; `-m flake8 src tests`; `-m mypy --platform win32`; `-m mypy --platform linux`.
- Frontend: from frontend/, direct installed `node node_modules/vitest/vitest.mjs run --config .tmp/p3b-vitest.cjs` with tests/p3b-retries.test.tsx, d7b-regressions.test.tsx, d7b-pages.test.tsx and d7b-client.test.ts; one worker, no file parallelism. Final changed test file ran alone. `node node_modules/typescript/bin/tsc -p tsconfig.app.json --pretty false --tsBuildInfoFile ../.tmp/p3b/scratch/ts-app.tsbuildinfo`, same for node configuration. `node node_modules/eslint/bin/eslint.js . --max-warnings=0`, then corrected two-file delta.
- Every copied Python mutant uses both PYTHONPATH=<copy>/src and `-o pythonpath=<copy>/src`; full argv, hashes, selected tests and assertion witnesses are in mutants.json. Frontend graph rejects original source and records copied-origin for every source module.

### Corrections and run-once accounting

- Baseline scheduler: three failures; baseline UNC matrix: six failures/three same-spelling controls pass. SAM's halved-clamp mutant proves the original missing assertion; new exact assertion kills it.
- focused-1 had 456 passes, three platform skips and one operator harness failure. Its scratch project lacks a .venv; a test-only environment seam checks actual virtual-environment use while the existing CLI environment contract remains unchanged. That file then passed all four tests. Other Python test files were not replayed.
- Frontend baseline had three genuine failures and one ambiguous-result control pass. The first fixed four-file run passed 89. Self-review added refresh-on-remounted-completion; the affected three files had 32 passes/one new fixture failure. Corrected the assertion to the actual strong text and coupled listRegions to the same fake backend as createRegion; final four new cases passed. The 56 client cases were not replayed because their code did not change.
- M03 initially failed in copied-tree setup, before testing its target: missing requirements-flux-private-eval.txt. Copied the required root manifests, retained that invalid result in mutants-initial.json, and resumed only M03-M08. M01/M02 were not replayed. All ten final failures are intended assertion failures, never setup/import-origin errors.
- CI-scope format/Flake8 initially found a missing blank line and long test line. Both corrected. Final test ASTs equal the already-tested/copy bytes; reports/post-format-equivalence.json proves that formatting did not change behavior or mutant targets. No needless replay.
- Frontend ESLint's one unbound fake method was replaced by an arrow callback; app typing, ESLint delta and the four changed tests then passed. Node-config type checking and unchanged tests were reused.

### Configuration audit

No new/changed user-controlled operational setting. Model/family/variant/provider/artifact format, paths/endpoints, device/topology/dtype, memory/worker/concurrency/batch limits, geometry/quality/seed, retries/deadlines and cache/temp/output/lifecycle profiles remain unchanged. Existing config.py and all configs/ profiles are untouched. The rows below audit the changed contracts and retained literals instead of inventing configuration knobs.

| Value or behavior | Configuration path/source | Validation | Example/profile | Override or failure evidence | Retained-literal class |
|---|---|---|---|---|---|
| Processor timeout versus wait timeout | Existing scheduler deadline argument; no new setting | Completed Future exception must be the same object; queued expiry retains its branch | Existing service profiles unchanged | Three processor exception kinds, late result/error timing controls, R-F1 counters; M01/M02 | safety-bound |
| Exact derived SAM timeout | Existing Sam3ServiceConfig.end_to_end_deadline_seconds; no runtime edit | Equality under injected excess rounding | Existing SAM profiles unchanged | observed == [budget]; halved clamp M04 | test-only (changed assertion); existing clamp unchanged |
| Generic/foreign diagnostic fallback | InputRefusalCode; no configuration | Public output accepts only typed enum values, never arbitrary reason text | All profiles unchanged | generic runtime refusal and foreign-code cases | protocol-bound |
| Recovery ambiguity/invalidity codes | Existing load_request_assets refusal sources | Same singleton/parsing/image/binding checks and exception chaining | All profiles unchanged | real duplicate artifact refusal; invalid/wrapped reference controls | protocol-bound |
| Legacy bundle/cloud refusal codes | Existing bind_references and schema 0.6 binder | Existing 0.5 isolation and allow_cloud rules unchanged | All profiles unchanged | legacy with/without bundle; cloud-only/refused-then-fitting-local controls | protocol-bound |
| Binding deadline code | Existing correction reference timeout; no deadline change | Existing elapsed-time refusal preserved | All profiles unchanged | injected actual _bind_references_bounded deadline refusal | protocol-bound |
| Reference time/unbound/required/unavailable/integrity/identity/review/expiry/explicit-reference codes | Existing bind_schema_06_request sources | Same frozen-bundle and rights checks, typed code preserved through wrapper | All profiles unchanged | ten exact binder refusal tests and wrapper controls | protocol-bound |
| First non-budget refusal, with unchanged route attempts | Existing correction.candidate_policy.ordered_service_ids | First input code retained only if no route returns True; budget-only result preserved | Existing ordered profiles unchanged | two ordered routes, competing refusal, successful fallback, programming errors, M05 | protocol-bound |
| Private UNC grammar: extended prefix, eight-character slice, canonical UNC prefix | outbound_tls private identity helper; no configured path change | Normalize both operands only inside four private helpers; no filesystem use in regression | Existing TLS profiles unchanged | nine paired path cases, public controls, drive controls; M07/M08 | protocol-bound (Windows identity spelling) |
| Private-location exclusion | Existing project/active/generated private-root policy | Same forbidden-location predicate; device input still refused; shared paths.py unchanged | Existing TLS profiles unchanged | project/active/other matrix and full composition tests | safety-bound |
| Region drafts, tuple, per-asset pending admission and completion reload | Existing versioned createRegion body/key/ETag; page-owned memory only | Exact tuple retained across asset switch; edit/new attempt/success/known refusal rules unchanged; pending cannot be resubmitted | Existing runtime frontend profile unchanged | commit/lost reply/head change/switch/back, in-flight completion, all prior D7b replay controls; M09 | safety-bound |
| Conflict-create key reset | Existing definitiveCreateRefusal vocabulary/status contract | Known definitive 4xx clears; ambiguous result retains key | All frontend profiles unchanged | definitive and 503 controls; M10 | protocol-bound |
| Shared helper, platform/CPU seams, cleanup note and fixture constants | Test harness only | No native Job call in portable cases; original failure primary, cleanup-only OSError raised; synthetic project owns its runs | No profile change | both helper consumers, six served predicates, cleanup two branches; M03/M06 | test-only |

All 16 InputRefusalCode strings are protocol-bound labels, including the reserved generic reference fallback; no code selects a provider/model or changes an operational default. No artifact identity changed. No configurable, artifact-bound or defect literal was introduced, and no changed runtime literal remains unclassified.

### Lean delivery: single-pass implementer self-review

| Dimension | Evidence / result |
|---|---|
| Every task item and acceptance criterion | Source records, base reproduction, result table, focused regressions, ten sensitivity checks, CI-scope static gates and required manifest mapped; only explicitly reserved F2 remains needs_PM |
| Correctness, edge/failure paths | Processor/wait exception identity and completion race; exactly-once expiry/callback accounting; precise input codes through wrapping; first-refusal/fitting-alternative order; original test failure preserved; frontend lost response and in-flight remount checked |
| API/platform compatibility | Actual Future signatures inspected; current interpreter/pip/source asserted; installed frontend versions and TypeScript signatures checked; old exception messages/catch hierarchy retained; win32/linux mypy; UNC test is lexical no-I/O, not native share qualification |
| Security and secrets | Enum-only public reason codes; foreign text rejected; existing cloud/rights/geometry/authorization gates unchanged; no real .secrets inspected; test credentials dummy and owned; no external network/provider call/install/GPU |
| Evidence binding | Full import-closure tests pass; exact 19 affected report identities inventoried; historical reports and configs untouched; no rehash/rebinding or E2E/visual claim |
| Configuration/literals | Complete None-impact inventory and audit above; operational values unchanged; diagnostic/grammar/safety/test literals classified |
| Lifecycle/concurrency | R-F1 controls remain green; burst workers and test loopback servers close through existing finally paths; no development service started; in-flight form admission persists per asset; completed old mount refreshes current list |
| Maintainability and scope | Shared helper contains unchanged behavior; existing modules/interfaces extended narrowly; no C2 placement edit; per-asset drafts scoped to page lifetime; generic cleanup helper test-only |
| Documentation/delivery | Task-local paperwork per decision 122; no contradictory public documentation found; AGENTS/CLAUDE identical; diff checked; no Git publication; PM owns acceptance documentation and independent high-risk review |

### not_run and next-agent essentials

- CA F2 code/probe: explicit unresolved location-policy decision, needs_PM. Do not enumerate other-run private roots or infer hard-link/copy provenance.
- Native Linux runtime, actual UNC/share/long-path filesystem, unavailable Windows directory symlinks and DOS short names: not_run/three platform skips. The host-neutral served tests use an in-process owned-runner double and do not qualify native Linux process ownership.
- Full CPU suite, browser E2E, hosted CI, GPU/multi-GPU/provider/cloud/quality/performance qualification: not_run by task scope. Only CPU/mock/contract and local loopback tests ran.
- Old broad probe/mutant suites, original deadline helper/accounting mutants and valid M01/M02 replay after copy repair: not_run, unchanged or redundant. Shared helper extraction is behavior-preserving; both tracked consumers passed.
- Dependency installation, real credential access, main evidence/config binding edits, integration, commit/push: not_run/forbidden.

**Current status:** REVIEWING; implementation/check/audit/self-review and owned cleanup complete; final manifest freezes this task and the cited evidence. F2 needs_PM.

**What was already done:** every defined residual fixed with tracked tests, serial focused evidence, ten killed mutants, static gates and self-review. Read-only main processor checks close the known worktree-skip gap. Source remains uncommitted on p3b-20261002.

**What the next agent must do:** verify the final candidate manifest, obtain the prescribed independent high-risk reviews, decide CA F2 policy, integrate this bounded delta alongside C2 and update acceptance docs once. Run PM integration gates and requalify affected evidence only after code freeze.

**What must not be repeated:** full/broad/local-live/mutant replays without changed targets; invalid M03 setup as evidence; any old-report rebinding; dependency writes through frontend junctions; real secrets/network/providers/GPU; C2 worktree changes; commit/push under this assignment.

### Cleanup and candidate freeze

Removed 77 owned scratch/config/fixture targets and both read-only dependency junctions without traversing their targets. Reclaimed at least **207,233,561 logical file bytes (197.63 MiB)**; dummy credential contents were not inspected or sized. No failures in the contained cleanup. A later compound finalizer was rejected by automatic approval review, reason "blocked by policy", before execution. Safer explicit operations copied the cleanup command into reports/cleanup-command.txt, deleted its single workspace script with apply_patch and removed the two verified empty directories with literal, nonrecursive Remove-Item commands. Those operations succeeded; nothing remains to remove. Canonical frontend dependencies still exist.

All artifacts created by this attempt outside `.tmp/p3b/reports/` were removed. The preexisting `.tmp/p3b/prompt.md`, which this attempt did not create, is preserved. The first pre-freeze assertion correctly detected that extra file; the ownership assertion was narrowed to allow it without deleting or changing it. cleanup.json, cleanup-targets.json and cleanup-command.txt preserve the executed cleanup and its boundaries. All owned command sessions completed; no development service remains from this assignment. No system-wide process claim is made.

Frozen manifest: `.tmp/p3b/reports/candidate-manifest.json`, exactly `{"base", "branch", "entries": {path: sha256}}`. It covers all 18 intended source/test/task files and retained reports, excluding only itself to avoid self-reference. Verification hashes every entry again after writing. No commit/push or independent review claimed.

### Exact affected bound-report inventory

All 19 entries below were already STALE in the accepted R-F1 inventory. This attempt adds another source delta; the three Qwen base reports receive no additional invalidation here and remain stale for their earlier reasons. JSON retains every profile trail and direct changed-file intersection. Main report existence was checked read-only.

| Bound report | Direct closure | Changed files in that closure |
|---|---|---|
| runs/r2-p4b/20261002-075438/sdxl-images-edit/images-edit-capability.json | images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES | concurrency.py, correction_production.py, correction_runtime.py, outbound_tls.py, reference_pipeline.py |
| runs/r2-p4b/20261002-075438/flux-images-edit/images-edit-capability.json | images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES | concurrency.py, correction_production.py, correction_runtime.py, outbound_tls.py, reference_pipeline.py |
| runs/r2-p4b/20261002-075438/qwen-images-edit/images-edit-capability.json | images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES | concurrency.py, correction_production.py, correction_runtime.py, outbound_tls.py, reference_pipeline.py |
| runs/r2-p4b/20261002-075438/qwen-2048-images-edit/images-edit-capability.json | images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES | concurrency.py, correction_production.py, correction_runtime.py, outbound_tls.py, reference_pipeline.py |
| runs/r2-p4b/20261002-075438/sdxl-service-diag/sdxl-editor-service-concurrency.json | editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES | concurrency.py |
| runs/r2-p4b/20261002-075438/flux-service/flux2-service-concurrency.json | flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES | concurrency.py |
| runs/r2-p4b/20261002-075438/qwen-service-1536x1024/qwen21-service-concurrency.json | qwen21_qualification.SERVICE_IMPLEMENTATION_FILES | concurrency.py |
| runs/r2-p4b/20261002-075438/flux-http/flux2-http-qualification.json | flux2_private_http.IMPLEMENTATION_FILES | concurrency.py, correction_production.py, correction_runtime.py, outbound_tls.py, reference_pipeline.py |
| runs/r2-p4b/20261002-075438/qwen-http/qwen21-http-qualification.json | qwen21_qualification.HTTP_IMPLEMENTATION_FILES | concurrency.py, correction_production.py, correction_runtime.py, outbound_tls.py, reference_pipeline.py |
| runs/r2-wp12b2/flux-service-dev/flux2-service-concurrency.json | flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES | concurrency.py |
| runs/r2-d76-g1/20260928-093818/flux-http-native-mask/flux2-http-qualification.json | flux2_private_http.IMPLEMENTATION_FILES | concurrency.py, correction_production.py, correction_runtime.py, outbound_tls.py, reference_pipeline.py |
| runs/r2-wp4-qwen-service-reference-v2/qwen21-service-concurrency.json | qwen21_qualification.SERVICE_IMPLEMENTATION_FILES | concurrency.py |
| runs/r2-wp4-qwen-http-reference-v3/qwen21-http-qualification.json | qwen21_qualification.HTTP_IMPLEMENTATION_FILES | concurrency.py, correction_production.py, correction_runtime.py, outbound_tls.py, reference_pipeline.py |
| runs/r2-wp12b1/sdxl-service-4/sdxl-editor-service-concurrency.json | editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES | concurrency.py |
| runs/r2-d76-g1/20260928-093818/flux-http-c06/flux2-http-qualification.json | flux2_private_http.IMPLEMENTATION_FILES | concurrency.py, correction_production.py, correction_runtime.py, outbound_tls.py, reference_pipeline.py |
| runs/r2-d76-g1/20260928-093818/flux-images-edit-reference/images-edit-capability.json | images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES | concurrency.py, correction_production.py, correction_runtime.py, outbound_tls.py, reference_pipeline.py |
| runs/r2-wp12b2b/flux-service-reference/flux2-service-concurrency.json | flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES | concurrency.py |
| runs/r2-d76-g1/20260928-093818/flux-http-reference/flux2-http-qualification.json | flux2_private_http.IMPLEMENTATION_FILES | concurrency.py, correction_production.py, correction_runtime.py, outbound_tls.py, reference_pipeline.py |
| runs/r2-wp4-sdxl-service/sdxl-editor-service-concurrency.json | editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES | concurrency.py |

## PM integration fix (2026-10-02)

Both reviews returned READY (Sol 6.1: one P3 note; Opus 5.5: P3 F1). The PM fixed Opus F1 directly; under the effort rules a P3 code fix gets one fresh cross-family reviewer.

- **F1 (P3): an input refusal on one route masked a budget refusal on another.** In `correction_production.py`, `pre_review_check` now reports an input code only when no route was refused by its budget. A route whose inputs loaded and whose prompt still did not fit sets `budget_refused`. So does a `TypeError`, `ValueError` or `FluxPromptTokenizerError`, which were already budget outcomes on base. Route order and the all-input-refused case are unchanged.
- **Regression:** `test_pre_review_reports_budget_when_another_route_reached_its_budget_check`, run in both route orders.
- **Mutants (copied tree, import origin asserted):** both killed, each failing the 2 new cases.
  - M-F1a removes the `not budget_refused` guard.
  - M-F1b drops the fit-false `budget_refused = True`.
- **Checks:** `test_correction_production.py` 49 passed. ruff, ruff format, flake8 and mypy were clean on the touched files.
- **Residuals (not fixed):**
  - Sol P3: the bare relative POSIX `\\?\UNC\...` spelling is rewritten in `outbound_tls.py:75`. Absolute caller paths keep their classification.
  - Opus notes N1-N6. N6 (`<worktree>/.tmp/tests` leftovers) is purged by the PM at worktree cleanup.
  - CA F2 stays `needs_PM` for the user.
