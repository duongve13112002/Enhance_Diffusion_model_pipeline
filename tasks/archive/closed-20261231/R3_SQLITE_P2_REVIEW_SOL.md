> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SQLITE-P2 merge review, round 1

**VERDICT: FAIL.** The merge-preservation checks pass; F1 proves a runtime lifecycle defect behind the requested Qwen residual. It is inherited from `59f5541`, not introduced by this resolution. PM must triage it as a separate fix or explicitly retain it as an unresolved residual; it must not be called only a timing failure. F2 records unexplained historical native crashes without inventing a cause or attributing them to final candidate bytes.

Reviewed `r3-sqlite-p2`, HEAD `b658a4642057d482a33c0a51d2884a26314f84c0`, against integration `59f5541` and SQLite `54898a4` (`r3-sqlite-driver-20261008`); merge base `4d3bee1`. Independent reviewer; requested assignment GPT-6.1 Sol / high effort. Runtime, tests, profiles, PM-owned files and Git metadata were not edited. Only this report and owned review scratch were written.

## Findings

### F1 — P2: repeated cancellation loses startup ownership

- **Bug class:** cancellation during cancellation cleanup; shielded work abandoned without terminal observation or a registered drain owner.
- **Location:** `src/image_correction/qwen_client.py:1536`–`:1538`, with `:1530` creating startup work and `:1591` draining only `_cleanup_tasks`. Triggering residual: `tests/unit/test_qwen_client.py:1270`.
- **Status:** **reproduced**, copied candidate source, labelled startup double; no model, service or provider started. See [probe source](../.tmp/review-sqlmerge-sol/reports/test_review_probes.py), `test_qwen_second_cancel_still_owns_startup`, and [output](../.tmp/review-sqlmerge-sol/reports/own-probes-fixed.txt).
- **Exact steps:** use the canonical environment below; run `run.py own-probes-fixed <scratch>/copy/src <scratch>/copy/test_review_probes.py`. The probe starts a real `asyncio.to_thread(context.__enter__)`; an event confirms startup entered. First `task.cancel()` sets the supplied cancel event and enters the shielded cleanup wait. Startup acknowledges that event but remains paused. A second `task.cancel()` interrupts the cleanup wait. Call `clients.drain_cleanup()` before releasing the startup event.
- **Observed:** acquisition task is terminal/cancelled; `drain_cleanup()` returns; `_cleanup_tasks == set()` while startup is still paused and its cleanup event is unset. Assertion: `owner returned and drain_cleanup returned while startup remained unowned`. Releasing startup then produces `Task exception was never retrieved` for `RuntimeError('labelled startup cancelled')`. Probe teardown releases and observes the worker's completion; no worker is left running.
- **Expected:** either the acquisition owner remains pending until startup/cleanup terminates, or ownership transfers to a tracked cleanup task which `drain_cleanup()` must await. The terminal startup exception must be consumed.
- **Full path / root cause:** first cancellation reaches `lease()`'s outer handler at `:1533`; `cancel_event.set()` requests cooperative cancellation; `await asyncio.shield(enter_task)` at `:1536` protects the inner task but still permits cancellation of its waiter. The second cancellation is swallowed by `except BaseException: pass`, then the original cancellation is re-raised. No `_track_cleanup()` handles `enter_task`. Installed CPython 3.12.10 `asyncio.shield` removes its inner completion callback when a cancelled outer waiter finishes while the inner task is pending, so it is not a terminal owner. Real `QwenSupervisorPool.lease()` retains a reservation across `context.__enter__()` (`qwen_service.py:610`–`:624`); `stop()` refuses active reservations (`:641`–`:648`). Thus premature drain completion can race service shutdown; this probe does not claim a permanent live-process leak.
- **Relation to reported timing failure:** the original `wait_for(task, timeout=0.1)` itself supplies the second cancellation when first-cancel cleanup exceeds 100 ms. Parallel scheduling can explain crossing that timeout; it does not explain away the lost ownership/exception. The unchanged original test passes serially in this review. Both Qwen source and test are byte-identical to `59f5541` (independent Git comparison in [audit](../.tmp/review-sqlmerge-sol/reports/audit.json)).
- **Minimal fix:** retain terminal ownership of startup through repeated cancellation, including handling successful late acquisition with exactly one `context.__exit__`; consume failed startup exceptions. Use the existing non-abandonable ownership seam or a tracked cleanup coroutine, preserving the original cancellation outcome. Add event-based regressions for second cancellation and both late startup outcomes. Merely raising the test's 100 ms timeout does not fix this class.
- **Sibling sweep:** original single-cancel/startup-failure test passes; the new automatic-reference worker's repeated-cancel drain and group-close probes pass; Gemini preparation cancellation/drain and settlement paths pass focused regressions. Source inspection finds late `release_task` ownership explicitly tracked at Qwen `:1544` and `:1579`, unlike startup. Successful late startup under repeated cancellation is **not_run**; the unowned failure path alone establishes F1. No merge-resolution mutant is spent on this unchanged parent path.

### F2 — native-crash diagnostic finding; attribution/severity unresolved

- **Bug class:** native process termination during instrumented parallel execution; insufficient causal evidence for closure.
- **Location/evidence:** `tasks/R3_SQLITE_P2_TASK.md:115`; [fatal log](../.tmp/sqlmerge/reports/instrumented-interrupted.txt):6, :74, :140, :156; [worker failures](../.tmp/sqlmerge/reports/instrumented-failures.txt):116–:122. First displayed native frame is `correction_jobs.py:2913` in `_validate_open_database`, reached through `_connection`, artifact/review validation and automatic-use preparation. That is an observed stack, **not a proved faulting instruction**.
- **Status:** historical worker crashes **verified from retained raw logs**; not reproduced on final bytes in this review. Four workers terminate (`gw0`, `gw2`, `gw3`, `gw4`); a further fatal diagnostic fragment appears without a distinct fifth attributable worker. Recorded items span authority, reference-smoke failure recording, SQLite import inventory and diagnostic-profile creation. The first displayed stack instead names the randomized peer-purge test; later stacks include `ntpath.realpath`, implausible capture line information and an incomplete YAML frame.
- **Exact recorded setup:** author's two-worker run with a temporary repeating 20-second stack dumper; retained `stack-*.txt` files start `Timeout (0:00:20)!`. The exact timer implementation is not retained in current `traceprobe.py`; that retained file has only origin assertions and failure logging. The interrupted run also predates final test-byte changes. An exact final-byte causal reproduction cannot be reconstructed from these artifacts alone.
- **Observed versus expected:** actual workers die with `Windows fatal exception: access violation` / `Not properly terminated`; expected diagnostic collection preserves worker execution. Neither disappearance after removing instrumentation nor disagreement between stack and xdist item proves instrumentation caused the crashes.
- **Root cause:** **unknown**. Native memory corruption, interpreter/dumper defects and instrumentation interaction are hypotheses, not findings attributed to production SQLite. No evidence ties these access violations to the WAL-reset corruption defect; do not conflate them.
- **Disposition/minimal next step:** keep this native-failure investigation open, preserve dumper source/parameters and byte/environment provenance if recovered, and diagnose in a separately authorized bounded native-debug task. No guessed runtime workaround or dependency change is justified. This is an unresolved diagnostic finding, **not a proved merge-introduced P0–P2 code defect** and not an additional basis for FAIL. Ordinary complete author evidence and this review's targeted native/worker checks cannot qualify absence of rare crashes. R3 native/release qualification remains separate.
- **Sibling sweep:** both-driver selected exceptions, import identity, connection closure, threaded busy handling, spawned mixed-WAL writes, real peer-purge schedules and all recorded crash-item classes were covered by focused selections without the custom timer; results below. Standard `PYTHONFAULTHANDLER=1` stayed enabled in workers and spawned children. Repeating the custom timer is **not_run**; a clean rerun is not treated as causal diagnosis.

## Residual classification and merge invariants

| Item | Independent conclusion |
|---|---|
| Profile drift at `test_correction_runtime.py:1025` | Confirmed inherited fixture failure. Current candidate requires `320 + 1080 + 20 = 1420` seconds; fixture provides 1120. Three-route job would require `240 + 3 * 1120 = 3600`, not 2600; later route-order assertion still expects two routes. Validator (`config.py:5838`, `:5847`) correctly refuses before mappings run. Current test reproduction and retained isolated-parent refusals agree; profile structural comparison preserves A3 values. Pin a valid two-route fixture or update its three-route budget/assertions; production configuration must not be weakened. |
| Qwen 100 ms residual | Inherited timing sensitivity plus F1's reproduced second-cancellation defect. Serial pass is not closure. |
| Four conflicts | Dependency docs contain both schema-8/all-process qualification text and pinned-wheel setup; Gemini preparation reaches `_admitted_edit`; smoke keeps `explicit_bytes`, selected exceptions/provenance and worker witnesses; registry keeps both weak maps/locks and A3 store/grant paths. |
| H/B/U/L | `_Release.hand_off` remains byte-unchanged from A3: one nonblocking B attempt, fresh durable U, local leaf L, rollback/close before invocation. Async preparation runs in a copied-context admitted worker. Final local check does not reserve B again or call `require_current`. |
| Gemini | Whole automatic plan is released before role reservation/transport accounting. Preparation runs off-loop on every safe retry. Destination callback precedes A3 L; task cancellation is checked after callback/clock behavior and immediately before SDK invocation. No await/thread hop exists between final guard and invocation. Logging protection and refusal propagation survive. |
| Other transports | Async Qwen/Images invoke their existing callbacks directly after the shared final guard. Sync Qwen/Images retain synchronous H. Buffers remain owned through invocation and clear on success/error/cancellation; explicit nested plans shadow and restore the outer release context. |
| Revocation/purge boundary | Pre-H durable revocation and writer contention remain fail-closed; leases/store door and purge drain survive. Local operation/group/scope/lease/expiry/deadline controls are rechecked at final admission. Decision 176a allows one invocation after already-admitted authority; this is not socket-time or cross-process destination recall. No stronger claim made. |
| Driver/native lifecycle | No `sys.modules` substitution; explicit selected driver/types/exceptions survive. Connections qualify actual SQL engine/source identity, remain owner-local and close on failure/normal exit. Native stdlib correction-job engine remains 3.49.1 and unwired, an explicit part-2/release gate. Bounded mixed-WAL success cannot qualify unfixed writers. |

## Shared-file and scope audit

Independently recomputed intersection of parent deltas: **22 paths**, exactly the handoff set. All twelve resolver-path SHA-256 values match. [audit.json](../.tmp/review-sqlmerge-sol/reports/audit.json) owns exact paths and comparisons.

| Intersection group | Result |
|---|---|
| Ten `configs/` paths | Recursive YAML comparison with `59f5541`, removing only `sqlite_driver`, `sqlite_minimum_version`, `sqlite_accepted_risk`, finds every other value equal. No profile change hidden by resolution. |
| `docs/dependencies-and-environments.md`, `docs/note/README.md` | Both parent content sets retained; note index contains A3/N061 and SQLite evidence. Old qualification/review-status prose remains historical, not current live acceptance. |
| `candidate_coordinator.py`, `gemini_correction_route.py` | A3 automatic dispatch and immutable binding retained; local cancellation signal, durable destination preparation and single-use final token admission retained. |
| `config.py`, `requirement_runtime.py` | A3 settings/identity omission retained; required driver policies survive; shared-ledger factory forwards planner policy. Correction-job driver execution deliberately excluded. |
| `flux2_private_http.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py` | AST set comparison finds both parent module inventories included without duplicates. Full evidence-scope test selection passes. |
| `gemini_editor.py`, `gemini_reference_smoke.py`, `reviewed_authorizations.py` | Conflict/source and consumer/registry tests above; smoke inventory also contains both parent sets without duplicates. |

## Coverage and research evidence

| Dimension | Coverage / result |
|---|---|
| Correctness / edge / failure paths | Source/parent diffs, merge regressions, route/registry failures, pre-H accounting, safe retry, buffer lifetime; merge checks pass. |
| Authorization / evidence binding | Whole-plan gate, lease-bound private store door, exact one-use destination authority, both implementation inventories, stale evidence handling; pass within declared H/176a boundary. |
| Concurrency / cancellation / cleanup | Off-loop native preparation, B rollback before dispatch, repeated-cancel drain, group close, late-operation refusal; merge paths pass; F1 inherited startup ownership fails. |
| SQLite/native/platform | Installed engines, selected exceptions, both-driver busy/WAL/close/spawn checks; pass bounded Windows CPU checks. F2 remains unexplained; Linux/CI not inferred. |
| Configuration / literal classes | Row-by-row audit below; no new resolver setting/default. Profile fixture drift confirmed; part-2 execution exclusion explicit. |
| Security / secrets / paths | No credential path inspected, no real provider/network/model/GPU use. Copied probes/mutants, isolated source assertions, owned temp/cache paths; no Git metadata writes. |
| Tests / documentation / scope | Twelve resolver paths verified against manifest; 22 intersections audited; three new delta mutants; original author static logs sampled after hash verification. |
| Performance / quality / deployment | No qualification claim. Observed durations are test execution only. No live service, inference, release or all-platform conclusion. |

| Primary source/version | Verified fact / evidence class |
|---|---|
| Candidate and both Git parents | Project-owned interfaces/order/lifecycle examined raw; source-verified. No new external integration in resolution. |
| Canonical CPython 3.12.10 installed `asyncio/tasks.py` / `threads.py` | Shield protects inner work but not its cancelled outer waiter; cancelled outer removes callback before pending inner completes; `to_thread` copies context and uses executor. Raw installed source and copied-source experiment; [primary.json](../.tmp/review-sqlmerge-sol/reports/primary.json), [shield source](../.tmp/review-sqlmerge-sol/reports/asyncio-shield.txt). |
| pysqlite3 distribution 0.6.1; stdlib 3.12.10 | Measured SQL engines 3.53.4 / 3.49.1, distinct sources and exceptions; native experiment. Legacy risk text used only for CPU compatibility. |
| google-genai 2.23.0 installed `_gaos/google_genai.py` | Existing async interactions API accepts timeout/body; no provider call. Installed-source signature, source-verified. |
| Existing N061 / SQLite part-1 research | WAL-reset fix floors and all-process caveat reused as documented parent research; no network refresh authorized. Current engine identity separately measured. |

## Configuration audit

Configuration impact: **no runtime edit by reviewer**; resolution adds internal preparation/admission/context behavior, not deployment settings. The rows below verify the resolver's retained audit, rather than treating parent audit claims as test results.

| Value/behavior | Path / validation | Profile/example | Override/refusal evidence reviewed or run | Literal class |
|---|---|---|---|---|
| Whole-plan H, registered lease/use/scope/process, operation/group | Internal allowlist; `_check_release`, B/U/L and exact store identity | Existing automatic-reference profiles | Merge union invalidation cases, off-loop/source probes, pre-H no-charge | safety-bound |
| Lease TTL / expiry margin | `correction.references.use_lease_ttl_seconds` / `expiry_safety_margin_seconds`; strict bounds | Ten shared profiles preserved | Parent config tests reviewed; current lease-deadline and post-preparation refusal cases run | configurable |
| Absolute request and monotonic cap | Durable job deadline / configured service timeout; equality refuses | Existing service profiles | Forward-aware H and monotonic-cap cases run | configurable |
| H attempts | `correction.store.handoff_max_attempts`; bounded positive integer | Same profiles | Non-default 4-attempt real-peer override and refusal run | configurable |
| H backoff | `correction.store.handoff_retry_backoff_seconds`; strict positive finite bound, deadline-capped | Same | 0.012 override and real-peer refusal run; parent cap regression inspected | configurable |
| Gemini transport attempts | `correction.gemini.max_safe_transport_attempts`; existing 1–3 bound | Existing Gemini profiles | Safe retry repeats preparation/admission; pre-H no charge; expiry retry run | configurable |
| Candidate/support/SDK deadlines | Context deadlines / Gemini timeout; final checks before and after token consumption | Existing route profiles | Route live-control refusal, pending task cancel, preparation drain run | configurable |
| Shared ledger driver | `requirement_planner.sqlite_driver`; closed selection, origin and setup gate | Profiles explicitly pysqlite3 | Both-driver smoke exceptions/import identity and profile audit; parent override test inspected | configurable |
| SQLite minimum | `requirement_planner.sqlite_minimum_version`; numeric/live gate independent of fix floors | Explicit 3.51.3 | Installed identity measurement; parent minimum/override/refusal tests inspected | configurable |
| Accepted risk | `requirement_planner.sqlite_accepted_risk`; whole-string ASCII validation | Explicit null | Parent override/refusal/property source inspected; test-only legacy native probe reason measured | configurable |
| Destination exact identity, expiry, one use, local revocation | Weak token map/pop, registry-bound immutable authorization | Internal authority protocol | Exact/reused/forged/wrong-registry/expiry/revoked token tests run | safety-bound |
| Worker ownership, cancellation/drain, final callback selection, None sentinel/context reset | Internal admission/owned-work APIs; live check and finally cleanup | No user setting | Double cancel/group close; explicit shadow; success/error/cancel reset; three mutants | safety-bound |
| Wire blocks, roles, reason codes, SDK flags | Existing editor/accounting contracts | Existing provider profiles | Editor/route/consumer tests and installed SDK signature | protocol-bound |
| Wheel identities / evidence module inventory | Existing immutable approved identities; union of both inventories | Pinned platform table | Parent/source comparison, scope tests, installed distribution/engine | artifact-bound |
| Fixture IDs/digests, real-store WAIT=30, short deadline probes | Tests only; production bounds unchanged | Labelled doubles/CPU fixtures | Golden/intersection tests, exact short-deadline cases, lifetime probes | test-only |

Other model/provider/device/memory/topology/geometry/batch/cache/output values are unchanged by resolution. No unclassified resolver deployment literal found. `correction.store`'s three SQLite fields are schema/profile reservations with **execution not implemented here**; they cannot qualify the correction-job runtime.

## Checks, commands and not_run

Canonical interpreter `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; CPython 3.12.10 / pip 25.0.1 verified. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONFAULTHANDLER=1`; worktree `PYTHONPATH` and `pytest -o pythonpath` use forward-slash `src`; copied runs use their own copied `src`. Import origin asserted before each run; inherited env covers spawned children. TEMP/TMP, hypothesis/cache and basetemps under `.tmp/review-sqlmerge-sol/`. Maximum xdist setting 2. No custom repeating traceback timer.

Exact node selections and subprocess commands are retained in `reports/*-command.json`; [run.py](../.tmp/review-sqlmerge-sol/run.py) defines common environment and asserts source origin. Only delta/own-probe selections ran, never the full suite.

| Check | Actual outcome |
|---|---|
| `delta-fixed` — merge, Gemini route, registry, reader inventory, off golden; `-n 2` | 195 passed in 75.39s |
| `gate-delta` — consumer lifetime, H retry/pre-H accounting, H deadlines, Gemini preparation/final admission; `-n 2` | 73 passed in 72.84s |
| `sqlite-delta` — driver/import, smoke selected exceptions, threaded busy, mixed-process WAL, close, evidence scopes; `-n 2` | 77 passed in 58.47s |
| Copied own lifetime/context/cancel/close probes | 6 passed across the initial lifetime selection (3) and corrected fixture selection (3). Initial three probe fixture failures were reviewer errors: dropping the strong stored-registry owner; corrected, not production findings. |
| Copied Qwen second-cancel probe | 1 substantive failure, F1; no setup/collection issue in that reproduction |
| `residuals` — profile mapping and original Qwen startup test, serial | Profile refusal reproduced; Qwen passed: 1 failed, 1 passed in 3.45s |
| `boundary-and-crash-items` — deadline/retry/refusal/purge and all recorded crash-item classes; `-n 2` | 31 passed in 286.64s; no worker/native crashes |
| M-shadow: preserve outer release instead of explicit None sentinel | Killed: 1 substantive failure, inner plan sees outer release |
| M-reset: omit worker-path context reset | Killed: 3 substantive failures, stale release survives success/error/cancel |
| M-drain: bypass terminal worker drain | Killed: 1 substantive failure, cancelled owner ends before worker resumes |
| Parent/resolver/profile/inventory audit, Git diff check, rules equality | Twelve hashes match; 22 intersections; ten profile comparisons; both inventory unions/no duplicates; Qwen unchanged; AGENTS/CLAUDE byte-equal; `git diff --check` passes |
| Author static evidence sampled, not rerun | Exact `ruff format --check` output: **`47 files already formatted`**. Ruff: `All checks passed!`; mypy: `Success: no issues found in 197 source files`; Flake8 empty/exit 0. These are verified retained author logs, not reviewer executions. |

Reviewer scaffolding failures are recorded: initial delta run exited 3 because its basetemp parent was absent; initial own-probe collection lacked `tests/unit` helper import path; initial installed-SDK lookup used a nonexistent module. These were corrected before relying on the corresponding evidence; none is counted as a native failure or mutant kill.

After cleanup, reproduce copied probes by recreating `<scratch>/copy/src` from this worktree's `src` and copying `reports/test_review_probes.py` into `<scratch>/copy/`; the archived command JSONs then apply unchanged. The six accepted independent probe cases total 6 passes; F1 is the separate substantive failure. Unselected author test files and partially sampled files are listed in [not-run.json](../.tmp/review-sqlmerge-sol/reports/not-run.json).

**not_run:** worktree/full suite; unsampled unchanged parent tests (exact file selection inventory retained in reports); original author M1/M2/M3 replays (logs sampled, three new changed-line mutants instead); successful late Qwen startup after second cancellation; repeated stack timer/native causal reproduction (F2 lacks exact instrumentation provenance); isolated-parent profile reruns (reuse raw parent refusals plus independent profile/validator comparison); part-2 correction-job wiring/qualification; fresh Ruff/format/mypy/Flake8 (no suspicion or changed bytes justifying repeat); Linux/CI; GPU/model/provider/cloud/network/install/download, quality or performance qualification; commit/stage/push. No test double is live inference evidence.

## Handoff

- **Current status:** REVIEWED / FAIL for F1; merge-resolution preservation checks pass; native diagnostic F2 remains open.
- **What was already done:** exhaustive source/parent/intersection/configuration/evidence/lifecycle review, bounded Windows CPU/native/mock checks, copied independent probes and three killed delta mutants; report only.
- **What the next agent must do:** PM triages inherited F1 and native diagnostic F2 without attributing them to the merge author; fix/test the whole startup-ownership class in a separately scoped task or explicitly retain the residual. Part-2 and release/platform qualification remain separate. This review supplies neither a code fix nor release acceptance.
- **What must not be repeated:** broad full-suite runs in this worktree, same-byte author statics/old mutants, custom repeating stack timer, production deadline weakening, historical evidence rebinding, credential access, Git metadata writes, cleanup of another task's scratch.
- **Cleanup/process/Git:** removed 53,743,669 bytes (51.25 MiB), 2,561 files from verified owned copies/mutants/basetemps/temp/cache/hypothesis; no links/junctions traversed. About 94 KiB of small reports plus cited runner/cleanup scripts remain; [cleanup.json](../.tmp/review-sqlmerge-sol/reports/cleanup.json) records totals. Every test/runner exec session terminated; [owned-processes.json](../.tmp/review-sqlmerge-sol/reports/owned-processes.json) is empty after excluding the checking process's own Windows interpreter-launch ancestors (the initial broad check transiently counted that launcher). This report is the only tracked-path change authored here; final Git status also contains a concurrent untracked `tasks/R3_SQLITE_P2_REVIEW_CLAUDE.md`, untouched by this reviewer. No staging/commit/push.
