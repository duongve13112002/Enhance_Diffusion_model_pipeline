> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Agent Task and Configuration Audit Template

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:** R3-SQLITE-P2 fix round 1, attempt 1 of the fix chain.
- **Responsible role:** Developer under the explicit PM triage; no agent assignment.
- **Task difficulty and assigned model:** High-risk async lifecycle/evidence; user assigned Codex GPT-6.1 Sol. Host model identity is not independently exposed.
- **Reasoning effort and reason:** User assigned high; preserve cancellation ownership and final transport authority.
- **Preloaded skills:** Repository config-audit and handoff-report (read locally).
- **Objective:** Fix all six deduplicated items in one pass; retain Sol F2 as a PM residual.
- **Current status:** REVIEWING; all six triaged repairs complete, inherited inventory residual retained.
- **What was already done:** Both reviews and the merge task read fully; clean HEAD 4e8c30354d187d841ab16cb71ccfaabd553de131 verified. Actual branch is r3-sqlite-p2-20261008.
- **Scope and affected files:** Qwen startup ownership; admitted worker retry cancellation; tracked review probes; fixture; Gemini hash inventory; SQLite note and index; this report.
- **Expected output:** One reviewable file change set, bounded checks, 4-8 copied-source mutants, exact paths for PM commit.
- **Acceptance criteria:** Exactly one startup owner through termination; late success exits once; failure consumed; original cancellation preserved. Interruptible backoff; final default guard killed by tracked regression; valid non-default fixture; truthful evidence scope and audit.
- **Constraints and security cautions:** Canonical read-only venv; no installs/network/providers/models/GPU, credential inspection, Git metadata writes or PM-owned live-file changes. Owned .tmp/sqlfix1, at most two pytest workers, faulthandler.enable only.
- **What must not be repeated:** Repeating traceback watchdog; broad full suite; old parent/mutant replay; historical evidence rebinding.

### Research required before code

Verify installed shield/to_thread and condition wait lifecycle; trace project admission revocation/close, Qwen reservation ownership, Gemini dispatch and evidence producers. Reuse the two reviews as the pre-code attack catalogue: repeated cancellation, late success/failure, busy backoff, worker-to-loop invalidation, nested context and terminal drain. No new provider integration.

### Configuration impact

No setting/schema/profile/default added or changed. Lifecycle ownership and retry waiting change internally. Preserve CorrectionStoreLimits.handoff_max_attempts / handoff_retry_backoff_seconds (1-100 / finite >0 through 60 seconds), declared in existing correction profiles. Async Qwen per-call timeout and OpenAIImagesEditorSettings.request_timeout_seconds include off-loop H preparation; audit this existing merge behavior explicitly. Managed stop reserve/deadlines remain unchanged. Model/provider/device/geometry/batch/storage settings are unaffected. Fixture-only non-default service budgets must satisfy RuntimeSettings cross-field validation.

## Completion report

- **Work completed:** All six triaged items implemented; review probes promoted/extended into tracked tests; corrected focused run 30/30; eight changed-line mutants killed under the strict environment.
- **Result and evidence:** Windows CPU unit/native SQLite/mock_contract only. Corrected requested selection: **1 failed, 5732 passed, 5 skipped, 1 warning in 1037.10s**; sole failure reproduces on original HEAD. Scoped regressions 30/30; eight killed mutants; all static checks pass. Exact runner commands, environment/origin assertions and raw outputs: [.tmp/sqlfix1/reports](../.tmp/sqlfix1/reports/).
- **Important changes and reasons:** Transfer startup ownership before any cancellable await; shield drain observers; consume terminal cleanup errors while preserving original acquisition cancellation. Shared condition wakes on child/parent/group revocation or closure without a polling interval or new deployment setting.
- **Problems, risks and remaining work:** Original runner compound PYTHONPATH broke peer startup; those runs are discarded for acceptance and preserved. One JSON-depth inventory failure also reproduces on copied original HEAD; disposition below. Sol F2 remains PM-owned; no causal native-crash conclusion or repeating watchdog experiment. Fresh independent review and PM Git delivery remain pending.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Shield / thread ownership | Canonical CPython 3.12.10 asyncio/tasks.py and threads.py; Sol review primary evidence | raw installed shield; review source summary | Cancelling a shield waiter leaves backing work alive; terminal ownership must be retained explicitly; to_thread copies context | source-verified |
| Interruptible bounded wait | Canonical CPython 3.12.10 threading.py Condition.wait_for | raw installed source | Rechecks predicate under lock, releases lock while waiting, uses monotonic remaining timeout | source-verified |
| Project authority lifecycle | admitted_threads.py, auto_reference_access.py at 4e8c303 | raw | Child admissions chain to parents/groups; Task.cancel revokes waiter synchronously; B/U/L and final loop guard remain separate | source-verified |
| Qwen reservation | qwen_client.py; qwen_service.py:610-648; Sol F1 | raw client; review source trace | Successful context enter needs one exit; failed enter must be observed; tracked cleanup is drained before pool stop | source-verified |
| Gemini dispatch / evidence | gemini_editor.py:352, 437-454; gemini_smoke.py:836; Claude N1 | raw | Admitted operation and final access guard govern every SDK editor invocation; smoke inventory omits both modules | source-verified |

Raw installed-library evidence is retained in [primary.json](../.tmp/sqlfix1/reports/primary.json). No new provider API, dependency or network research was needed or authorized.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| H attempts | config.py:CorrectionStoreSettings -> correction_jobs.py:CorrectionStoreLimits; correction.store.handoff_max_attempts | Existing strict integer 1-100; same B/U/L and exhaustion refusal | configs/dev.yaml and configs/linux-h200.yaml; correction example profiles unchanged | test_configured_handoff_retry_precedes_transport; test_retry_profile_override_reaches_store_factory; test_handoff_retry_configuration_rejects_invalid_values | configurable |
| H backoff | correction.store.handoff_retry_backoff_seconds | Existing finite (0,60]; deadline-capped retry_delays; own/parent/group checks around interruptible wait | Same; shipped 0.05s retained | New validated 10s override/cancellation/close matrix; pre-sleep/pre-retry refusal; existing 0.012/0.123 override and invalid-value tests | configurable |
| Async Images request timeout includes H preparation | editor.services.<route>.images_edit.request_timeout_seconds -> OpenAIImagesEditConfig | Existing finite (0,3600]; admitted transport task wait starts before _invoke_transport/H; timeout revokes admission and returns openai_images_timeout_ambiguous, even with zero SDK calls | Existing dev/H200/Images example profiles, unchanged | test_images_request_timeout_covers_worker_handoff_preparation (2s override, paused worker, revoked admission, no SDK); Images override/refusal tests | configurable |
| Qwen call deadline scope | requirement_planner.request_timeout_seconds / enclosing provider work_deadline; vision.request_timeout_seconds -> QwenClientConfig | Provider timeout_at(work_deadline) encloses request/H; direct AsyncQwenClient timeout_seconds remains a forwarded SDK cap and does not itself time H | Existing dev/H200/provider profiles, unchanged | test_qwen_provider_enforces_work_cutoff_when_client_ignores_timeout; test_qwen_provider_rejects_invalid_deadline_inputs; Qwen config/timeout tests | configurable |
| Managed teardown reserve and absolute/work deadlines | Existing Qwen supervisor maximum_stop_seconds; vision.shutdown_timeout_seconds; planner cleanup reserve | Finite deadlines, work precedes absolute, reserve exceeds maximum stop allowance; no deadline/default changed | Same managed profiles | test_async_managed_pool_rejects_invalid_deadline_contracts_before_lease; bounds-client-close regression; six repeated-cancel startup outcomes | configurable |
| Startup ownership / terminal observation / drain shielding | Internal AsyncManagedQwenClientPool lifecycle | Acquisition owns enter until cancellation; tracked cleanup then owns enter plus exactly one successful exit; callback consumes errors; cancelled drain cannot cancel backing tasks | No user choice | test_async_managed_pool_repeated_cancel_owns_late_startup (success/failure/exit_failure x cancelled drain); original single-cancel test; M1-M3 | safety-bound |
| Admission condition and parent/group state transitions | Internal AUTHORITY_LOCK, Condition.wait_for, admission allowlist | Same linearization lock; wait releases lock; revoke, close and begin_close notify all; predicate rejects wrong process/parent/group | No worker/polling setting added | New cancellation/group-close/parent-revoke/parent-close matrix; M4; existing admission tests | safety-bound |
| Default final union guard / ContextVar lifetime | Existing internal final_admission_in_callback=False; Gemini=True | Final loop check still follows worker H with no yield to invoke; explicit plans shadow outer context; clear after terminal invoke | No user setting | New three default-guard invalidations, off-loop/reset/error/cancel and nested-plan probes; M5 | safety-bound |
| Gemini implementation inventory | gemini_smoke._implementation_sha256 | Hash both access/admission source modules traversed by every SDK editor call | Existing evidence contracts; historical bytes unchanged | test_gemini_smoke_hash_binds_every_call_admission (both files); M8; full evidence-scope tests | artifact-bound |
| Worker refusal message and existing reason codes | Existing AutoReferenceRevokedError / timeout reason protocol | Fail closed; no transport or new outcome; literals describe authority refusal | Existing consumers | Pre-sleep/pre-retry/cancel/close refusals; M6-M7 | protocol-bound |
| Three-route fixture budgets and assertions | Test-only dev profile copy: candidate=1440, job=4600, support=320 | RuntimeSettings validator unchanged: candidate >=320+1080+20=1420; job >=240+3*1440=4560 | Tests only, no profile edits | test_configuration_factories_consume_non_default_operational_values | test-only |
| Test delays, events, outcome labels and synthetic identifiers | Tests only: WAIT=30, backoff=10, cancellation bound=1, Images timeout=2; first-cancel message | Events order startup/cancel/wait/drain; numbers are hang guards or explicit override observations | Labelled doubles/native fixtures | Corrected focused regression selection and mutants | test-only |

Other model/family/variant/task/format/provider/endpoint/path/device/topology/dtype/RAM/VRAM/worker/batch/geometry/inference/cache/temp/output settings are untouched. Literal inventory above covers every new runtime literal: internal None/False/timeout mechanics are safety-bound, module filenames artifact-bound, refusal text protocol-bound; fixture values test-only. No defect literal or hidden material default retained.

## Per-item disposition and sibling sweep

| PM item | Root cause / disposition | Sibling sweep |
|---|---|---|
| Sol F1 (P2) | Second cancel interrupted a shield waiter, swallowed cancellation, and left enter unregistered. Fixed with tracked startup+exit cleanup; failed enter and late exit exceptions observed; original cancel message preserved. Cancelled drain observers are shielded too. | Success/failure/exit failure, first/second cancellation, cancelled drain, existing release-task tracking and deadline validation tested. All src shield sites inventoried below. |
| Claude F1 (P3) | Worker time.sleep was unaware of admission revocation; busy B refused before L so retries continued. Fixed with own admission checks before waits/retries and a revocation-notified condition. | Gemini/Qwen/Images share the worker; own cancellation, adapter/group close, parent revoke/close, revocation before wait and after timeout tested. Sync dispatch-thread time.sleep remains unchanged; SQLite H remains bounded and non-interruptible. |
| Claude F2 (P3) | Correct default final guard had no killing tracked test. Added lease/scope/parent-operation invalidation after worker H and before loop resumption. | All three refuse invocation; removal M5 fails all three. Gemini callback-owned guard retains existing no-loop-gap coverage. |
| Fixture drift | Old candidate/job budgets and two-route assertions no longer matched the three-route profile. Pinned valid non-default three-route budgets; validator unchanged. | Exact factory mappings, order and SDXL resource domain checked. No production budget changed. |
| Claude N1 | Gemini base inventory omitted access/admission modules on every SDK editor call. Added both and sensitivity regressions. | Source trace: operation at gemini_editor.py:352, release at :452, final guard at :438. Broader inventories already include these modules. Stale scopes listed below. |
| Claude N2/N3 | Missing timeout scope audit and outdated note review status. Added explicit Images/Qwen scope rows; note/index now cite Sonnet PASS recorded by 54898a4. | Direct AsyncQwenClient SDK timeout is distinguished from the enclosing provider work cutoff; no false whole-call timeout claim. Sonnet report and 54898a4 commit inspected. |

### Complete shield-plus-swallow source inventory

[shield-sweep.json](../.tmp/sqlfix1/reports/shield-sweep.json) retains all **32 shield sites in 13 modules**, including the new drain observer. This is a source sweep, not live qualification of unrelated services.

| Module / pattern group | Result |
|---|---|
| qwen_client | Startup gap fixed; existing late releases already tracked; drain cancellation now preserves all tracked owners. |
| correction_gate, gemini_requirement_provider | Cancellation paths use wait_non_abandonable_task for terminal observation; settlement timeout/cancel drains its cancelled task. No second-cancel shield-and-ignore pending startup path. |
| knowledge_api, knowledge_production | Pending requests/drains/close handles retained; repeated-cancel drain loops reach terminal result/exception. Exception swallowing follows observation, not abandonment. |
| managed_embeddings | Load/encode/join ownership retained by workers and drain helpers; shield failures go through repeated-cancel terminal loops. Futures remain queue-owned. |
| openai_embeddings, openai_images_editor | Embedding close drains through repeated cancellation; Images close task remains instance-owned and can be awaited by later close calls. No unregistered startup. |
| qwen_embedding_backend, reference_retrieval | Repeated-cancel join loops; callers consume futures' exceptions and lexical worker result after terminal completion. |
| resources | wait_non_abandonable_task loops through cancellation. _run_async_cleanup and AsyncResourceLease use a direct second await (second cancel can propagate into cleanup); manager records STOP_FAILED rather than claiming completion. This is a separate callback-cancellation contract, not fixed/qualified here. |
| correction_api, embedding_server | No blanket cancellation swallow: bounded error/timeout paths consume/retain runner results, while cancellation may propagate before those callbacks. General HTTP-owner cancellation is outside this managed-startup fix and remains source-only/unqualified; no universal ownership-safety claim. |

No second unregistered shield-plus-BaseException-ignore startup was found. The last two groups are explicitly not promoted to non-abandonable lifecycle evidence.

### Regression table

| Tracked regression / provenance | Cases / invariant |
|---|---|
| test_async_managed_pool_repeated_cancel_owns_late_startup (Sol F1 extended) | 6: late success/failure/exit failure x drain cancellation; owner pending until terminal; exit once; exceptions consumed; first cancellation preserved |
| test_async_managed_pool_cancels_startup_and_waits_for_cleanup | Original single-cancel case now event-based; 30s is a hang guard, replacing the flaky 100ms/polling expectation |
| test_handoff_backoff_interruptible_on_cancellation_or_close (Claude latency probe extended) | 4: validated non-default 10s backoff, first H busy; cancel/group-close/parent-revoke/parent-close finish within 1s; one H, no SDK |
| test_revoked_worker_neither_sleeps_nor_retries | 2: refuse before wait, and after wait expiry before another H |
| test_default_guard_refuses_invalidation_after_worker_handoff (Claude default guard probe extended) | 3: lease/scope/operation invalidation; no invoke; M5 |
| test_async_plan_off_loop_lifetime_and_reset (Sol probe) | 3: success/error/cancel; SQLite off-loop, all encodings, buffers live until invoke ends, context reset/clear |
| test_nested_explicit_plan_shadows_outer_release (Sol probe) | 1: explicit identity preserved; None sentinel inside nested invoke; outer context restored |
| test_prepare_waiter_terminal_drain_and_close (Sol probe) | 2: second cancel/group close during H; drain retains work, no release/invoke, buffers clear after terminal |
| test_gemini_smoke_hash_binds_every_call_admission | 2: changing either copied source module changes the Gemini base hash |
| test_configuration_factories_consume_non_default_operational_values | 1: valid three-route override maps exactly |
| test_images_request_timeout_covers_worker_handoff_preparation | 1: 2s request timeout expires while worker preparation is paused; TIMED_OUT/openai_images_timeout_ambiguous; admission revoked; zero SDK calls; close drains worker |
| test_configured_handoff_retry_precedes_transport | 4: sync/async x peer released/held; test observes the new admission wait seam while retaining exact non-default delays, B attempts and real peer outcomes |

The corrected 30-case focused selection passed. Full importing selection also covers existing merge/Gemini/Qwen/Images/configuration tests. Claude golden probe is already represented by existing golden tests and verified parent reports; repeating parent export is not_run. Claude watchdog probe is not_run per the explicit timer prohibition.

### Targeted mutants

All corrected runs are serial on separate src copies under .tmp/sqlfix1/src-copy, with strict PYTHONPATH=source, master/child origin assertions and no in-place mutation. Exact substitutions: [mutants-corrected.json](../.tmp/sqlfix1/reports/mutants-corrected.json); commands/outputs: reports/M*-corrected-command.json / M*-corrected.txt. Only substantive assertion failures count. The earlier compound-environment mutant logs remain preserved, but are not accepted evidence.

| Mutant | Focused result / wrong outcome |
|---|---|
| M1-startup-owner: omit track_cleanup | Killed, 6 failed: cleanup owner set empty while startup pending |
| M2-late-exit: omit successful late exit | Killed, 4 failed / 2 passed: exit count zero |
| M3-drain-shield: cancel cleanup through gather | Killed, 3 failed / 3 passed: owner/startup terminal before underlying thread released |
| M4-revoke-wakeup: omit revoke notification | Killed, 1 failed: cancellation waits full 10s |
| M5-default-final-guard: delete validate_transport_release | Killed, 3 failed: all invalidations invoke transport |
| M6-before-sleep: remove pre-wait admission check | Killed, 1 failed: revoked worker enters a wait |
| M7-before-retry: remove post-wait admission check | Killed, 1 failed: extra H retry after revocation |
| M8-gemini-scope: omit access module from inventory | Killed, 1 failed: changed admission bytes leave evidence hash unchanged |

### Stale evidence scopes

Source inventory [stale-scopes.json](../.tmp/sqlfix1/reports/stale-scopes.json): Gemini base diagnostic and bounded qualification reports; Gemini reference (including diagonal/reference experiments sharing this inventory); FLUX HTTP and Qwen HTTP qualification; served Images micro-batch and capacity-one reports, plus reports binding these hashes. Also stale: reviewed-placement `placement_implementation_sha256` and WP8 `implementation_closure`, which hash the whole package and therefore change with every source edit. Qwen/FLUX/SDXL base/service inventories contain none of the four original fix modules and are not independently staled by that fix; binding HTTP/served and whole-package scopes are stale. This describes the original fix's scope; later integration source edits require their own scope audit. No saved report, approval or runtime digest was rewritten/rebound.

### Checks and not_run

Canonical read-only interpreter D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe, CPython 3.12.10 / pip 25.0.1. PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONFAULTHANDLER=1. Corrected PYTHONPATH and pytest -o pythonpath are exactly worktree or copied forward-slash src. The owned origin plugin is loaded through the runner's sys.path only. TEMP/TMP/cache/basetemp under .tmp/sqlfix1. Plugin asserts origin and environment in master and both workers; only faulthandler.enable, no repeating timer.

| Check | Result / raw evidence |
|---|---|
| Corrected focused regressions, including real peer startup | 30 passed in 55.48s; regressions-corrected.txt / regressions-corrected-command.json |
| Corrected requested importing selection, 45 files, -n 2 | **1 failed, 5732 passed, 5 skipped, 1 warning in 1037.10s (0:17:17)**; sole failure is the copied-HEAD-proven inventory residual; zero worker/native crashes. suite-corrected.txt / suite-corrected-command.json / test-paths.json. rg helpers without test_ names are imported by the selected modules. |
| Ruff on final 9 changed Python paths | All checks passed!; ruff-final.txt |
| Ruff format --check, exact final output | **9 files already formatted**; ruff-format-final.txt |
| Flake8 on same paths | Exit 0, no checker output; flake8-final.txt |
| Mypy, project pyproject.toml | Success: no issues found in 197 source files; mypy.txt |
| Eight corrected targeted mutants | All killed; M*-corrected.txt; no setup/collection kill counted |
| Copied original-HEAD inventory probe | 1 failed with identical sqlite_driver.py dynamic-import mismatch; baseline-inventory.txt / provenance JSON |
| Git diff --check | Passed on explicit change-set paths |

Initial lint preparation found three ordinary lint/style issues (two unsafe suppress suggestions, one long test line); corrected before the final passing checks. Test-only wait instrumentation and timeout regression then justified one final lint/format/flake8 check. Runtime source bytes stayed unchanged, so mypy was not repeated.

### Runner failure and bounded residual

- **Invalid environment evidence (not acceptance):** regressions.txt: 25 passed; suite.txt: 45 failed, 5687 passed, 5 skipped, 1 warning in 2383.29s; final-delta.txt: 4 failed, 1 passed in 134.41s; first M*.txt / mutants.json. The runner appended the plugin directory to PYTHONPATH, violating the exact-source requirement. Of the 45 broad failures, 44 hit Peer.__init__/receive before readiness; auto_reference_a8_peer.py:26-29 treats the whole PYTHONPATH as one source path. The last failure is the independent inventory residual below. Corrected runner loads the plugin through sys.path; all four peer retry cases pass. No source/prod workaround or timeout weakening was used. See the [lesson](LESSONS_LEARNED.md#2026-10-08-r3-sqlite-fix-runner-compound-pythonpath).
- **Inherited JSON-depth inventory residual, reproduced:** tests/unit/test_json_depth.py:391; sqlite_driver.py:107. Expected inventory equals fixtures/r3_depth_inventory.json; observed additional UNKNOWN-PARSER-CAPABILITY for importlib.import_module(name) at index 171. The four changed runtime files were restored from original 4e8c303 in a copied tree; the exact mismatch reproduces there (1 failed in 19.48s). Root cause is unclassified selected-driver dynamic import in the existing scanner/manifest contract, not a new parser or this fix. Minimal PM next step: classify that closed driver import in the existing inventory rules/fixture without exempting other dynamic imports. This task does not alter the parser scanner, SQLite driver, manifest or production validation.

**not_run:** worktree full suite (prohibited); installs/downloads/external network/provider/model/GPU/cloud calls (not authorized); Linux/CI and live quality/performance (unavailable/out of scope); correction-job part-2 wiring (excluded); repeating traceback watchdog/native causal investigation (Sol F2 PM residual); old accepted author/reviewer mutants and parent exports (unchanged bytes, no justification); fresh independent high-risk review and stage/commit/push (PM-owned). No qualifying result is inferred from an invalid run.

Exact selected skips (no override/retry): test_auto_reference_a8.py::test_linux_fork_cannot_use_inherited_authority_or_unlock_parent (Linux-only); test_loopback_composition_security.py::test_public_ca_link_into_another_run_private_directory_is_refused[symlink], ::test_other_run_private_directory_junction_to_public_ca_is_refused[symlink], and test_loopback_test_security.py::test_run_root_symlink_is_refused_when_supported (Windows directory-symlink privilege unavailable); test_loopback_composition_security.py::test_windows_real_private_ca_short_junction_alias_is_refused (host volume supplied no DOS short alias). Existing Starlette BlockingPortal alias deprecation is the one warning; no native failure is inferred from it.

Reproduce accepted checks with the canonical interpreter and environment above:

~~~text
python .tmp/sqlfix1/reports/run.py suite-corrected
python .tmp/sqlfix1/reports/run.py regressions-corrected tests/unit/test_r3_sqlite_p2_fix1.py tests/unit/test_qwen_client.py::test_async_managed_pool_repeated_cancel_owns_late_startup tests/unit/test_qwen_client.py::test_async_managed_pool_cancels_startup_and_waits_for_cleanup tests/unit/test_correction_runtime.py::test_configuration_factories_consume_non_default_operational_values tests/unit/test_evidence_hash_scopes.py::test_gemini_smoke_hash_binds_every_call_admission tests/unit/test_auto_reference_a8_fix1.py::test_configured_handoff_retry_precedes_transport
python .tmp/sqlfix1/reports/mutants.py
python .tmp/sqlfix1/reports/checks_final.py
~~~

Full subprocess arrays (including pytest -o pythonpath, basetemp and plugin setup) are in each cited *-command.json. Mypy was run once using checks.py with --config-file pyproject.toml and an owned cache; only the later test-only delta was relinted.

### Self-review and exact paths for one PM commit

| Dimension | Checked |
|---|---|
| Correctness / edge / failure paths | Late success/failure/exit failure; original cancellation; first/second cancel; cancelled drain; retries before/after wait; final default guard; explicit nested context and all invoke outcomes |
| Security / authority / evidence | Same B/U/L and final loop guard; own/parent/group revocation; no new permissive route; Gemini inventory sensitivity; unchanged historical evidence |
| Concurrency / lifecycle / cleanup | Condition waits release L; no polling interval; worker drain before buffer clear; cleanup owner retained until enter/exit terminal; exceptions consumed; source-wide shield sweep with limits stated |
| Configuration / literals / APIs | Row-by-row audit, validated overrides/refusals and valid fixture; installed CPython primary source; no new deployment field/default, provider call or platform-specific runtime logic |
| Tests / docs / storage / Git | Tracked review probes and eight copied mutants; invalid environment separated; copied baseline residual; note/index status; lean lesson; no PM live-file or Git metadata write |

Exactly these 13 authored paths belong to the fix commit (reports remain ignored local evidence):

~~~text
src/image_correction/qwen_client.py
src/image_correction/admitted_threads.py
src/image_correction/auto_reference_access.py
src/image_correction/gemini_smoke.py
tests/unit/test_qwen_client.py
tests/unit/test_correction_runtime.py
tests/unit/test_r3_sqlite_p2_fix1.py
tests/unit/test_evidence_hash_scopes.py
tests/unit/test_auto_reference_a8_fix1.py
docs/note/sqlite-driver-part1.md
docs/note/README.md
tasks/LESSONS_LEARNED.md
tasks/R3_SQLITE_P2_FIX1_TASK.md
~~~

The lesson records the repeated child-environment mistake; it is not a PM-owned live snapshot. AGENTS/CLAUDE remain unchanged and byte-identical. [fix-sha256.json](../.tmp/sqlfix1/reports/fix-sha256.json) freezes all 13 paths; changed runtime sources are LF. Explicit-path git diff --check passes. HEAD remains 4e8c30354d187d841ab16cb71ccfaabd553de131 on r3-sqlite-p2-20261008; 11 existing files are modified, and the new test/task are untracked. No staging, commit or push occurred.

Cleanup removed **566,374,247 bytes (540.14 MiB), 17,874 files** from journaled source copies, basetemps, temp and tool caches; [cleanup.json](../.tmp/sqlfix1/reports/cleanup.json). No links/junctions traversed and no other task's scratch removed. Only reports remain under .tmp/sqlfix1 (about 483 KiB before the final manifest). [final-processes.json](../.tmp/sqlfix1/reports/final-processes.json) is empty: all own exec sessions/test runners and known descendants terminated. WMI process inspection was denied; the fallback used installed psutil to observe only owned roots/descendants and PID/create-time-bound prior records, without terminating peers. No live model inference or provider call occurred.

## Handoff

- **Current status:** REVIEWING; scoped repairs complete and ready for independent delta review. The requested selection is not green because of the inherited JSON-depth inventory residual; no release acceptance claimed.
- **What was already done:** Six triaged items, all tracked review probes, corrected 30-case regression pass, eight corrected killed mutants, requested 45-file selection, static checks, row-by-row audit, copied-HEAD residual reproduction, stale-scope/source sweep and owned cleanup/process closure.
- **What the next agent must do:** PM triages the inherited inventory residual, arranges two fresh high-risk delta reviewers, and stages/commits only the 13 listed paths. Keep Sol F2 and correction-job part 2 separate; do not rebind stale evidence.
- **What must not be repeated:** Same-byte broad runs, old parent/golden/mutant replay, repeating faulthandler timer, historical evidence rebinding, production-validation weakening, installs/network/providers/models/GPU, credential inspection, PM-owned file or Git metadata writes, other tasks' scratch cleanup.

# Agent brief footer (append verbatim to every brief; decision 183)

Rules that agents most often break. Breaking one fails the handoff.

1. **Environment:** project `.venv` only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `pytest -o pythonpath` set to your worktree `src` with forward slashes; assert the `image_correction` import origin first; pytest `-n` at most 2; basetemp, `TEMP` and `TMP` under `<worktree>/.tmp/<task>/`. No installs, GPU, model loading, downloads, provider or network calls unless the brief allows them.
2. **Never** open, list, search, copy or print `.secrets/`; never run Git commands that write `.git` (the PM stages and commits); never edit PM-owned files (`tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/DECISIONS_INDEX.md`).
3. **Do not assume.** Verify every library behaviour, default and file claim against installed source or a primary document and cite it; label anything unverified as an assumption. If the brief is ambiguous about product semantics, permissions or model identity, stop and report the question instead of guessing.
4. **Report truthfully:** quote the exact output of `ruff format --check`; list every test and mutant not run as `not_run` with a reason; never describe a test double as live evidence.
5. **Mutants and probes** run on a copied source tree under your scratch directory, never in place (another agent may be reading the worktree).
6. **Subprocess and multi-process tests** enable `faulthandler`; a worker crash, access violation or hang is a finding to diagnose and report, never ignored or retried away.
7. **Leave nothing running:** stop every server, worker, test runner and background command you started; no detached processes after your reply.
8. **Clean up** your own scratch before the handoff, keeping only small reports the handoff cites; never recurse through links or junctions.
9. **Configuration:** no hardcoded deployment or user choice; every new or changed setting is validated, in the relevant example or profile, and has an override and a refusal test; classify every retained literal.

One-line form for Gemini prompts (agy accepts one line without double quotes):

Rules: work and read only inside your workspace; no subagents, file explorers, web, URL or network tools, read the exact files the task names and finish in this one session; never read or mention any .secrets path; run no commands unless the task says so; do not assume - cite the file or primary source for every claim and label anything unverified as an assumption; if the task is ambiguous, write the question instead of guessing; report truthfully and list what you could not check; leave nothing running.
