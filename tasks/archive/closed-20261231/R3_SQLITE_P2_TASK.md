> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 SQLite P2: merge resolution only

Created from [AGENT_TASK_TEMPLATE.md](AGENT_TASK_TEMPLATE.md) before runtime edits.

## Task brief

- **Task name:** SQLite part-1 / A3 merge resolution; part-2 wiring excluded.
- **Responsible role:** Developer, delegated merge resolution.
- **Task difficulty and assigned model:** High-risk authorization; user assigned GPT-6.1 Sol on Codex.
- **Reasoning effort and reason:** Assigned high; preserve two accepted authority and lifecycle contracts.
- **Preloaded skills:** Repository config-audit and handoff-report.
- **Objective:** Resolve four conflicts and silent intersections over 59f5541 while retaining all accepted checks.
- **Current status:** REVIEWING.
- **What was already done:** PM started the merge of r3-sqlite-driver-20261008; both sides accepted.
- **Scope and affected files:** Four conflicts, semantic intersections, bounded regression tests, this task file.
- **Expected output:** Reviewable file edits, transport union table, exact checks and handoff.
- **Acceptance criteria:** One final synchronous union admission immediately before each transport; no blocking SQLite on the loop; unchanged reservation order and bounded retry; selected-driver import inventory.
- **Constraints and security cautions:** Edit files only; no Git metadata writes, PM live-file edits, installs, network/provider/model/GPU calls or secrets access. Canonical read-only venv; owned scratch below .tmp/sqlmerge; at most two pytest workers.
- **What must not be repeated:** Part-2 wiring, broad full suite, prior accepted mutants or dependency setup.

### Research required before code

Project-source reconciliation only: identify accepted H ordering, worker ownership, destination-token preparation and synchronous admission. Reuse accepted research; no new external API.

### Configuration impact

No new settings, schema fields, profiles, material defaults or provider/model choices. Preserve correction.references and correction.store handoff limits/deadlines, Gemini transport attempt budget, selected SQLite policies and destination-token lifecycle. Source changes reconcile callbacks and worker/local admission; correction_jobs driver wiring remains excluded. Audit retained safety/protocol literals and inherited configurable behavior below.

## Completion report

- **Work completed:** Four conflicts resolved; all 22 shared-file intersections and 13 new A3 modules swept; merged callbacks/owned async release/final union guard; compatible fixtures, source-derived golden pins and tracked regressions.
- **Result and evidence:** Requested 54-file selection: 2,925 passed, 6 skipped, 2 classified residual failures; final serial delta 9/9; worker-origin probe 3/3; all static checks pass; three mutants killed. Evidence is Windows CPU unit/native SQLite/mock_contract, not provider/model/quality qualification.
- **Important changes and reasons:** Preserve H's single reservation and post-H Gemini accounting; finish durable work off-loop; one synchronous local union admission at dispatch. Ten shared profiles retain every A3 value; historical gate hashes remain unchanged.
- **Problems, risks and remaining work:** Pre-existing profile-drift fixture fails on both parents; unchanged 100 ms managed-pool probe fails under parallel load and passes serially. Independent review, PM staging/merge commit and part-2 wiring remain pending.

### Research evidence

| Question | Source and version | Read | Finding | Evidence class |
|---|---|---|---|---|
| Accepted reference boundary | R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md; R3_INTEGRATION_TASK.md; auto_reference_access.py at 59f5541 | raw source and task summary | H uses one B reservation, U durable validation then L leaf checks; reserve Gemini role only after H; released buffers owned until invocation returns | source-verified |
| Accepted SQLite boundary | R3_SQLITE_DRIVER_TASK.md; docs/note/sqlite-driver-part1.md; Gemini route and registry incoming branch | raw | Durable preparation in owned worker; single-use registry token consumed by synchronous loop guard, with cancellation/deadlines rechecked; decision 176a permits one invocation after concurrent post-admission revocation | source-verified |
| Worker cleanup | resources.py and admitted_threads.py in merged source | raw | Owned worker waits until completion under cancellation; context is copied; OperationGroup provides live parent admission | source-verified |

## Merge resolution

Parents: integration `59f5541d8e1db6c85d948b95cc6d53752b106f17`, accepted SQLite `54898a44702dbff64f5c9b28cc16b5cda6661912`, merge base `4d3bee180c3962479133532db94880be4d2ab9cb`. Branch `r3-sqlite-p2-20261008`. Git index is deliberately untouched: UU entries remain until PM staging.

### Conflict decisions

| Exact path | Resolution and reason |
|---|---|
| docs/dependencies-and-environments.md | Preserve integration text plus incoming pinned wheel/setup section; additive dependency documentation. |
| src/image_correction/gemini_editor.py | Preserve A3 whole-plan release and post-H role/attempt claims. Forward incoming preparation through `_admitted_edit`; run it in owned worker after client construction. Bind SDK callable before the single synchronous union guard, retain both post-callback logging protection and pending cancellation checks, then invoke without yielding. |
| src/image_correction/gemini_reference_smoke.py | Union `explicit_bytes` with `SqliteRuntimeIdentity` imports; retain incoming selected exceptions, identity fields and owned-worker witness/accounting reads, plus A3 carrier treatment. |
| src/image_correction/reviewed_authorizations.py | Union imports including `Never`; initialize both weak maps, both locks and revoked-ID set. Preserve A3 `store` property and automatic-grant code, plus incoming destination preparation, single-use token consumption and revocation APIs. |

### Single final admission and reservation ordering

H remains the accepted durable decision-176a boundary: the existing `_Release.hand_off` is unchanged, with one B reservation per attempt, U durable revalidation and L leaf check, rollback before transport. Moving H to an admitted worker changes execution location, not transaction ordering. No duplicate B reservation is introduced by final admission. Gemini reserves its role and claims its transport attempt only after H, just as the accepted A3 code did. Safe transport retries rebuild the whole release and repeat preparation; handoff-busy retry policy remains deadline-capped.

`src/image_correction/auto_reference_access.py` now prepares all automatic async releases in admitted owned workers. Cancellation revokes the worker token synchronously and drains backing work before clearing resolved containers. `_TRANSPORT_RELEASE` is scoped and reset; explicit plans shadow an outer release. The final local guard reads no database and never calls `require_current`. Direct async callbacks use that guard immediately before invocation; Gemini selects callback-owned final admission because its accepted ledger/preparation awaits occur after H.

| Transport call site | A3 conditions in final synchronous guard | SQLite-side conditions / prior worker evidence | Last check to invocation |
|---|---|---|---|
| GeminiEditorAdapter `_interaction_call` -> `client.aio.interactions.create` (both IMAGE_EDIT and REFERENCE_EVIDENCE, each safe retry) | Live OperationAdmission and parent/group; scope/process/dispatch owner; registered lease and active use; lease, absolute request and monotonic retry deadlines after callback | Route callback consumes one registry-bound destination token; local revocation, expiry, authorization identity; owned/task cancellation and candidate/support deadlines; durable source/policy/reference validation and witness writes already complete in worker | `validate_transport_release(validate_destination)` then pending `Task.cancelling`, then `await call(blocks)`; no await/thread hop before SDK invocation |
| Gemini correction route | Same adapter guard over source/guide/reference plan | `prepare_dispatch` off-loop; `validate_dispatch` checks cancellation and both deadlines before and after single-use token consumption | Routes through the sole adapter SDK site; no second reservation |
| Gemini reference smoke / live smoke / live qualification | Same adapter guard; explicit fixture plans need only live operation token/cancellation | Reference witness `pre_dispatch_prepare` off-loop; selected-driver policy/ledger identity and accounting before/after calls | Routes through same SDK site; no direct paid dispatch added |
| Async QwenClient `create_completion` callback | Whole-plan H plus final scope/lease/deadline/current-operation leaf check on loop | No destination-dispatch token API on this unchanged local VLM transport; A3 parent token is the operation token | Guard then immediate callback/await; all automatic durable reads off-loop |
| Async OpenAIImagesEditorAdapter `edit_image` callback | Same whole-plan and local union as Qwen; admitted editor operation/group | No SQLite-side destination-token API on unchanged provider-neutral Images Edit transport | Guard then immediate callback/await; no extra B |
| Sync Qwen and Images Edit | Existing whole-plan synchronous H unchanged; no event loop | No new SQLite token path on these unchanged synchronous transports | Existing H -> immediate invocation; no scheduling point |

The destination guard runs before L, preserving the registry's lock order; the final A3 leaf follows under L. Both belong to one synchronous function, with no scheduling point. Neither performs SQLite I/O. Decision 176a still permits the one invocation when another thread completes destination revocation after final token admission. This merge does not add cross-process destination revocation, socket-time authority or remote recall.

### Silent-conflict sweep

Exact set: `git diff 59f5541...r3-sqlite-driver-20261008 --name-only` intersect `git diff 4d3bee1 59f5541 --name-only`; report `.tmp/sqlmerge/reports/intersection.txt` (22 paths including the four conflicts).

| Non-conflicting intersection | Source result |
|---|---|
| docs/note/README.md | A3 N061 entry retained; incoming SQLite note entry appended. |
| src/image_correction/candidate_coordinator.py | A3 automatic-use dispatch and incoming local `dispatch_cancel_requested` both retained; final local signal avoids durable cancellation read. |
| src/image_correction/config.py | A3 references/retry policy and digest omission intact; incoming required SqliteSettings policy/identity classes retained. No resolution edits to profiles or schema. |
| src/image_correction/flux2_private_http.py | A3 modules plus sqlite_driver.py retained in IMPLEMENTATION_FILES. |
| src/image_correction/gemini_correction_route.py | Preparation/final guard split and A3 automatic support/dispatch both retained; dropped helper forwarding repaired in conflicting editor. |
| src/image_correction/images_edit_served_evidence.py | MICRO_BATCH_IMPLEMENTATION_FILES contains both module sets, without duplicate entries. |
| src/image_correction/qwen21_qualification.py | HTTP_IMPLEMENTATION_FILES contains both sets, including sqlite_driver.py. |
| src/image_correction/requirement_runtime.py | Factory still constructs A3 stages; shared ledger receives planner.sqlite_policy. |

Ten profile intersections: configs/dev.yaml, configs/external-sglang-qwen-image-2-1.example.yaml, configs/external-vllm-omni-flux2-klein-9b.example.yaml, configs/external-vllm-omni-flux2-klein.example.yaml, configs/linux-h200.yaml, configs/r1-c06-three-route-evaluation.example.yaml, configs/r1-gemini-planner-e2e.example.yaml, configs/r1-private-flux-evaluation.example.yaml, configs/r1-white-mug-e2e.example.yaml, configs/services/correction.example.yaml. A structural comparison to 59f5541, removing only the three incoming SQLite policy keys, proves every other value equals A3 (`profile-intersection-sweep.json`). No profile edited during resolution.

Import sweep: all 13 A3-added modules in `.tmp/sqlmerge/reports/a3-added-modules.txt` use no direct sqlite3/pysqlite3 import: admitted_threads.py, auto_reference_access.py, auto_reference_artifacts.py, auto_reference_audit.py, auto_reference_client.py, auto_reference_evidence.py, auto_reference_execution.py, auto_reference_keywords.py, auto_reference_negation.py, auto_reference_safety.py, auto_reference_stage.py, auto_reference_synthesis.py, auto_references.py. The selected-driver AST linter scans src and scripts; only sqlite_driver.py (the approved chokepoint) and correction_jobs.py (explicit deferred part-2 wiring) are exempt. No new exemption added.

Additional test intersections: A3 Gemini ledger fixtures need the incoming required `sqlite_policy`; three test files now use TEST_SQLITE_POLICY. Off-profile golden pins change only for the intentional accepted SQLite configuration delta: isolated accepted-54898a4 export and merged source produce identical nine hashes (`golden-incoming.json` / `golden-merged.json`). Gate bundle/edit/no-op hashes are unchanged. No saved runtime evidence is rewritten or rebound.

### Checks, mutants and limitations

Canonical interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, CPython 3.12.10 / pip 25.0.1, read-only reuse. Initial parent origin assertion bound `image_correction.__file__` to this worktree's `src/image_correction/__init__.py`; final suite and mutant children assert their own origins. Environment: PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONPATH=`D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-sqlite-p2/src`; pytest `-o pythonpath` uses that forward-slash source path. TEMP/TMP, basetemps, tool caches and final pytest cache are under `.tmp/sqlmerge/`. Final requested suite has at most two workers; mutants are sequential serial selections.

| Check / evidence class | Result / exact evidence |
|---|---|
| Initial Gemini editor selection, unit/mock_contract | 63 passed; initial seven new tests had fixture setup failures (missing policy/context), corrected before subsequent validation. `first-tests.txt` |
| Corrected seven union regressions, unit/native SQLite/mock_contract | 7 passed in 30.64s; `regressions.txt` |
| Final eight merge regressions with cancellation/drain, unit/native SQLite/mock_contract | 8 passed in 26.56s; `trace-tests.txt`; retained stack shows normal canonical bundle validation, not a stuck transport |
| Requested suite and direct shared-gate callers, unit/native SQLite/mock_contract | **2 failed, 2925 passed, 6 skipped, 2 warnings in 3747.98s (1:02:27)**. All 54 files completed; zero worker crashes. `bounded-tests-final.txt`, exact arguments in `bounded-tests-final-command.json`; list in `test-paths.json` plus test_qwen_client.py and test_openai_images_editor.py |
| Final test-byte delta / serial residual probe | **9 passed in 23.53s**: final new check-count/cancellation/union cases and the unchanged Qwen startup-cleanup probe. `final-delta.txt` |
| Fresh two-worker environment/origin probe | **3 passed in 3.76s**; master and both workers assert the exact worktree source, no user site and disabled bytecode. `worker-origin-probe.txt`, three `origin-*.json` records |
| Ruff on all 47 merged changed Python paths | PASS: `All checks passed!`; `ruff.txt`, `ruff-command.json`, `python-paths.json` |
| Ruff format --check, exact output | PASS: `47 files already formatted`; `ruff-format.txt`, `ruff-format-command.json` |
| Flake8 on same paths | PASS, no output; `flake8.txt`, `flake8-command.json` |
| Mypy, project configuration | PASS: `Success: no issues found in 197 source files`; `mypy.txt`, `mypy-command.json` |
| Profile and golden source experiments | Ten profile intersections preserve all other values; nine digests match accepted 54898a4, gate hashes unchanged; `profile-intersection-sweep.json`, `golden-incoming.json`, `golden-merged.json` |

Initial wide run and fail-fast parallel diagnostic were interrupted for classification; no terminal pass/fail count is claimed from their progress output. Tests/source evolved during the initial run, so its output is not final-byte evidence. The serial stack-capture probe passed. Failure capture records are deduplicated by node ID. The real-store fixture timeout used the inherited 0.5-second transport-double budget; real-store fixtures now use WAIT=30, while explicit short-deadline cases remain unchanged. The corrected fixtures passed the ordinary complete run; no production deadline changed.

The interrupted run with a custom repeating 20-second stack timer reported Windows native access violations across unrelated items (authority, reference smoke, import linter and diagnostic profile). Stacks and reported items disagreed. Timer removed; the ordinary complete run had **zero native crashes**. Root cause is not proven; instrumentation-associated crashes are not attributed to the runtime or counted as passed tests. Keep `instrumented-interrupted.txt` / `instrumented-failures.txt`; do not repeat that diagnostic timer. The unfixed stdlib correction-job engine remains the already-deferred part-2 qualification issue.

| Final-run failure class | Proof / expected versus observed | Disposition / minimal next step |
|---|---|---|
| Pre-existing fixture/profile drift, tests/unit/test_correction_runtime.py:1025 | Fixture overrides candidate=1120, support=320 and job=2600 and expects an old two-route order. Current profile has three routes and a 1080-second editor transport bound: candidate minimum is 1420; even at candidate=1120 the job needs 3600. RuntimeSettings refuses before the mapping assertions. Identical refusal reproduced from isolated 59f5541 and 54898a4 sources; `budget-integration-parent.json`, `budget-sqlite-parent.json`. | Test-only residual, not introduced by merge. PM can explicitly pin the fixture's two-route scenario and valid non-default budgets, or update it to the current three-route profile. No production setting changed to make it pass. |
| Unchanged timing probe under parallel load, tests/unit/test_qwen_client.py:1270 | Startup-cancel fake requires cleanup/CancelledError within 0.1 s; two-worker run gets TimeoutError plus a startup-cancelled future warning. This test and qwen_client.py are byte-unchanged from 59f5541; startup path invokes no reference release gate. Serial final-delta rerun passes. | Timing residual; not claimed fixed by the rerun. PM can triage scheduling/second-cancel behavior independently. No deadline weakening or runtime workaround. |

Known missing-worktree `.venv` residual: directory is still absent, but the specified environment produced **zero such failures** in this selection. Six skips are Linux fork inheritance (1) and unavailable Windows directory-symlink privilege (5); two warnings are Starlette's existing BlockingPortal alias deprecation. Linux behavior is not inferred.

| Mutant (resolved hunks only) | Focused outcome / wrong result |
|---|---|
| M1-preparation-forwarding: pass None instead of preparation callback | **Killed, 4 failed**: SDK success/send instead of destination revalidation refusal in revocation/cancel/deadline/token cases |
| M2-local-union: delete final `_check_release` | **Killed, 6 failed**: missed final check; SDK invoked after operation/scope/lease/deadline invalidation |
| M3-worker-selection: bypass automatic async worker branch | **Killed, 1 failed**: loop-side durable-read assertion produces gemini_request_failed instead of the valid completed edit |

Each has one asserted substitution in copied `src`, child origin assertion, serial focused tests and substantive regression failures; no collection/setup kill counted. `mutants.json` owns exact substitutions and child arguments; `M1-preparation-forwarding.txt`, `M2-local-union.txt`, `M3-worker-selection.txt` own tracebacks. Production bytes were never mutated.

**not_run:** part-2 correction-job driver wiring; worktree full suite; installs/network/provider/model/GPU/cloud calls; Linux/CI, GPU/quality/performance qualification; old accepted mutant replay; independent fresh review, staging, commit and push (PM next steps). No production secret opened or inspected.

### Self-review and exact resolution paths

| Dimension | Source/check coverage |
|---|---|
| Correctness and failure paths | Both accepted imports/maps/callbacks, all transport input plans and reservation order; no refusal swallowed; safe retries repeat preparation and final admission |
| Authorization/evidence binding | U/B/L preserved; single-use destination token; final scope/lease/operation/expiry/deadline checks; accepted 176a thread boundary; full evidence inventories |
| Concurrency/lifecycle | No SQLite in async preparation loop; registry callback before L; admitted cancellation immediate and backing-terminal drain; context reset and buffer clear after invocation |
| Configuration/literals | Row-by-row audit; selected policies explicit; profile/source golden comparison; synthetic timing budgets kept distinct from production |
| APIs/platform | Project-owned seams and installed CPython signatures; no new provider API or OS-specific runtime behavior |
| Tests/docs/Git/storage | Real-store and labelled-double regressions; producer/import linter; bounded suite/statics/mutants; four docs/code conflicts; file-only work with unresolved index left to PM |

Exactly twelve resolution-authored paths (incoming staged changes outside these are PM-owned merge state):

~~~text
docs/dependencies-and-environments.md
src/image_correction/auto_reference_access.py
src/image_correction/gemini_editor.py
src/image_correction/gemini_reference_smoke.py
src/image_correction/reviewed_authorizations.py
tests/unit/test_auto_reference_a8_fix1.py
tests/unit/test_auto_reference_consumer_lifetime.py
tests/unit/test_auto_reference_off_golden.py
tests/unit/test_auto_reference_reader_inventory.py
tests/unit/test_auto_reference_release_gate.py
tests/unit/test_r3_sqlite_merge.py
tasks/R3_SQLITE_P2_TASK.md
~~~

Reports retained under `.tmp/sqlmerge/reports/`; disposable basetemps, copied sources and caches are owned by this task. Cleanup totals below.

Cleanup removed **561,679,040 bytes (535.66 MiB), 26,934 files**: basetemps, both parent exports, three mutant copies, archives, tool caches and disposable scripts. `cleanup.json` records the verified root identity and totals; small cited scripts were archived inside reports before deletion. No links/junctions were traversed. `.tmp/golden-fixture/` is empty and retained because directory-creation ownership was not recorded; its exact generated synthetic file was removed. Other pre-existing/shared scratch roots are not inferred owned from their names. `owned-processes.txt` is empty; final process check below covers known spawned peers too. No server was started, and all tool exec sessions completed.

Final closure: `final-processes.json` records **zero** owned test runners or known spawned peers; `shared-fixture-root.json` records **zero** remaining entries in `.tmp/tests/`. Approximately 468 KiB of cited reports/scripts remain. `resolution-sha256.json` binds all twelve authored paths; `all-test-paths.json` lists all 54 files. Final scoped status has four UU entries (text resolved, PM staging pending), six modified existing Python paths and two new files. `git diff --check` passes; AGENTS/CLAUDE are unchanged and byte-identical. No staging, commit or push occurred.

Additional exact pytest commands, with the canonical interpreter and environment above:

~~~text
python -m pytest -q -n 0 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-sqlite-p2/src -o cache_dir=.tmp/sqlmerge/pytest-cache --basetemp=.tmp/sqlmerge/final-delta tests/unit/test_r3_sqlite_merge.py tests/unit/test_qwen_client.py::test_async_managed_pool_cancels_startup_and_waits_for_cleanup
pytest.main(['-q','-n','2','-p','traceprobe','-o','pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-sqlite-p2/src','-o','cache_dir=.tmp/sqlmerge/pytest-cache','--basetemp=.tmp/sqlmerge/origin-probe','tests/unit/test_sqlite_driver.py::test_configuration_requires_each_value'])
~~~

The origin probe was invoked by canonical Python `-c`, adding `.tmp/sqlmerge` to sys.path before importing pytest; its plugin source is retained in reports/traceprobe.py. Parent probes and mutations used archived reports/budget_probe.py, reports/golden.py and reports/mutants.py; their exact roots, substitutions and child arguments are in the cited JSON/logs. The ordinary 54-file command and four static command arrays are recorded verbatim in their `*-command.json` files.

### Configuration audit

The full incoming policy/owner audit remains in [R3_SQLITE_DRIVER_TASK.md](R3_SQLITE_DRIVER_TASK.md#configuration-audit); A3 settings remain in [R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md](R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md#configuration-audit). No new deployment setting or schema value is introduced by this resolution. These rows classify every selected/retained value or changed behavior on the resolved path; final outcomes are in the checks table.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Whole-plan H and registered lease/use/scope/process/operation binding | Internal authority contract; correction.references use lease policy | Existing B/U/L; final `_check_release` allowlist; one B per attempt | Existing auto policy, profiles remain off | test_gemini_union_gate_after_owned_preparation (operation/scope/lease); release-gate and one-door tests; M2 | safety-bound |
| Lease TTL | correction.references.use_lease_ttl_seconds | Existing strict positive bounded value; final lease deadline | Existing profiles unchanged | Auto-reference config overrides and deadline release tests | configurable |
| Expiry margin | correction.references.expiry_safety_margin_seconds | Existing strict range; lease already incorporates margin | Same | Auto-reference config and deadline boundary tests | configurable |
| Absolute request and retry cap | Durable job.deadline_at / existing configured job timeout | Existing aware timestamp; final wall/monotonic equality refuses | Same | New request_deadline / lease_deadline cases; A9/fix1 absolute/cap tests | configurable |
| H attempt budget | correction.store.handoff_max_attempts | Existing positive bounded count; unchanged hand_off and retry_delays | Existing profiles unchanged | A8 fix1 exact-attempt and pre-H no-charge tests | configurable |
| H backoff | correction.store.handoff_retry_backoff_seconds | Existing bounded delay; capped by both deadlines; no B/L during sleep | Same | A8 fix1 override/busy-cap tests | configurable |
| Gemini transport attempts | correction.gemini.max_safe_transport_attempts -> GeminiEditorSettings | Existing bound; repeat full release/preparation/guard per safe retry | Existing Gemini profiles | test_safe_retry_repeats_preparation_and_final_admission; release-gate retry lifetime | configurable |
| Candidate/support/SDK deadlines | CandidateExecutionContext deadlines and Gemini timeout_seconds | Route rechecks both before/after token consumption; SDK settings unchanged | Existing route profiles | test_post_admission_live_controls_refuse_dispatch; pending task cancel cases | configurable |
| Selected shared-ledger driver | requirement_planner.sqlite_driver | Existing SqliteSettings/SqlitePolicy closed driver selection; factory retained | Incoming profiles explicit pysqlite3 | test_profile_policy_and_override; test_smoke_sql_helpers_translate_selected_exceptions | configurable |
| Selected minimum | requirement_planner.sqlite_minimum_version | Existing canonical version/live engine qualification | Explicit 3.51.3 profiles | test_minimum_gate_precedes_store_file_creation; test_fixed_version_boundaries | configurable |
| Accepted risk | requirement_planner.sqlite_accepted_risk | Existing null / bounded whole-string printable ASCII policy | Explicit null profiles | test_configuration_rejects_ambiguous_policy; risk-reason property tests | configurable |
| Destination token identity, one-use expiry and local revocation | Existing ReviewedExecutionAuthorization / registry; no setting added | Existing weak-map pop and exact immutable authorization binding | Existing authorization protocol | test_reviewed_authorizations prepared-token expiry/revocation matrix and 176a thread schedule | safety-bound |
| Cancellation/drain/worker ownership | Internal admission token, Task.cancelling, OperationGroup | Immediate admitted-waiter revocation; backing-terminal drain before buffer clear; no new worker size | Existing admitted one-worker seam | New test_cancel_during_reference_worker_revokes_and_drains; editor preparation cancellation cases | safety-bound |
| final_admission_in_callback=False / Gemini=True; None context sentinel | Internal source-owned callback seam | False uses gate-owned final local check; Gemini True uses sole SDK-site union guard; scoped ContextVar reset | No user setting; preserves explicit plan identity | New union cases; Qwen/Images direct async tests; M3 | safety-bound |
| Wire blocks, reason codes, IMAGE_EDIT / REFERENCE_EVIDENCE roles, SDK flags | Existing editor/ledger contracts | `_interaction_call` and input projection preserved, no request-field change | Same model/runtime profiles | Gemini editor/route/reference/smoke tests | protocol-bound |
| Wheel/model/runtime identities in resolved docs and evidence | Existing pinned wheel table and immutable evidence protocols | No artifact relabelling/rebinding; both inventories retained | Incoming approved identities | Driver identity and evidence-hash scope tests | artifact-bound |
| Fixture IDs, hashes, policy, events, 30-second real-store hang budget | Tests only | Explicit TEST_SQLITE_POLICY; source-derived golden pins; real-store preparation is inside async timer now | Labelled test fixtures only; production budgets untouched; explicit 0.02/1e-9 deadline tests retained | New regressions; golden comparison; real-store consumer/release cases | test-only |

Model family/variant/task/format, providers/endpoints/paths, devices/topology/dtype/RAM/VRAM, workers/concurrency/batches, geometry/steps/guidance/strength/seeds, retries outside the listed paths, cache/temp/output settings and production retention/publication are unchanged by the resolution. Their accepted parent audits remain authoritative. correction.store SQLite wiring is explicitly reserved for part 2, never claimed implemented here.

## Handoff

- **Current status:** REVIEWING; merge-resolution candidate ready for independent review, not an R3 release verdict.
- **What was already done:** Four file conflicts, all intersections/import and producer inventories, off-loop durable preparation/final union admission, frozen parent comparisons, requested checks, three killed mutants and classified residuals. Part 2 has not started.
- **What the next agent must do:** PM arranges fresh high-risk reviews, triages the two existing test residuals, stages resolved files/new task and commits the merge. Coordinate part-2 wiring separately; keep old implementation-hashed live evidence stale.
- **What must not be repeated:** Same-byte broad suites/accepted old mutants; repeating stack-dump timer; weakening production deadlines, rebinding historical approvals/evidence, installs/network/model/provider/GPU calls, secrets access, PM live-file edits or Git metadata writes from this agent.

**Lessons for PM:** Quiet buffered pytest output was not proof of a stall; the serial stack showed ordinary bundle validation. Prefer live failure records and normal pytest handling. The temporary repeating stack timer correlated with unrelated Windows worker crashes; its exact cause remains unproven and the ordinary run did not reproduce them. This session changed no PM-owned lesson/status/context file.
