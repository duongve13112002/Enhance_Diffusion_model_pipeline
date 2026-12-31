> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 8: independent Sol implementation review

**VERDICT: FAIL.** One reproduced P2 class remains: purge contention is classified by the SQL statement that failed rather than by whether durable revocation D already exists. Two marker schedules report `not_committed` after D; completion contention reports an invalid API request. Automatic reads remain refused in these reproductions. No new P0/P1 or unauthorized automatic release is claimed. One reasoned P3 concerns a short scheduling guard in a regression test.

Assignment: fresh GPT-6.1 Sol reviewer, high effort, 2026-10-08. Branch `r3-a3-20261007`, candidate `61d3f4e87e7c3b7b5c6815daa45bebb1384afcdd`, delta `76a7a2c..61d3f4e`; runtime base `71feac4`. This report is agent review under user delegation. The other review is independent; its findings were not read or used. Existing tracked files were not edited. No commit, push, installation, GPU/model/provider/network call or credential inspection occurred.

User decision 176a governs: authority holds at H, the internal handoff commit. A later revocation can leave the already committed invocation runnable; the A8-11 test correctly permits that invocation and rejects subsequent use. This review does not require an egress owner or authority at SDK entry/socket write.

## Scope, research and configuration impact

Read the revised attempt-8 brief and acceptance list, Sol design review, Gemini Part 2 catalogue, A7-fix round-2 findings, implementation handoff/research/audit, local and parent working rules, task template, applicable lessons and startup indexes. Inspected the nine changed runtime modules, all changed tests/profiles/docs, and reachable registry/store/placement/preview/lineage/consumer paths. Applied `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md`. Their formatting requirements are applied in this report; the assignment prohibits editing the central plan/status/context and implementation task files.

**Configuration impact:** review only; no runtime configuration changes. Audited `CorrectionStoreLimits`, the corresponding store configuration, automatic-reference TTL/margin, existing consumer deadlines/retries/capacity, schema 8 migration, zero-wait B, process identity, monotone close, terminal ownership, refusal protocol, and the three changed profile comments. No deployment setting is introduced by this review. CPU fixtures and caches were redirected below `W/.tmp/review-a8-sol`.

| Research question | Source/version | Read form | Finding | Evidence class |
|---|---|---|---|---|
| SQLite reservation and fresh readers | Astra research E11/E20/E22, Fable advisory; `correction_jobs.py` at candidate; Python 3.12.10 / SQLite 3.49.1 | Existing primary-source research, raw project source, real spawned processes | BEGIN IMMEDIATE excludes other writers; private B has zero busy timeout; read-only rollback does not advance generation. No production retained pre-B read view or validator writer found. | documented via reused research / source-verified / experiment |
| Clock and fork binding | Sol design findings R8-SOL-F1/F2; revised D6/I9; candidate access, grant, lease and admitted-operation code | Raw | Final clock/comparison precede the final local recheck. PID and exact dispatch-thread identity are checked. Native fork execution is unavailable on Windows. | source-verified / experiment for callback cases; Linux not_run |
| Completion/cancellation semantics | Astra E13; candidate `admitted_threads.py`; tracked task/thread and Images regressions | Existing Python research and raw code | Backing termination, proxy cancellation and ownership callbacks are separate; result reconciliation runs on the owner loop. | documented via reused research / source-verified / experiment |
| Schema fence and restart | Candidate version gates and initialization; actual archived `71feac4` binary in a child process | Raw and experiment | Quiescent migration preserves instance/history/rows; real old process refuses next open. | source-verified / experiment |
| SQLite release qualification | N061 and changed dependency documentation; measured runtime version | Raw project research and environment probe | Local SQLite 3.49.1 remains unqualified for release; no runtime substitution was attempted. | documented via reused research / experiment |

Research and configuration tables were present in the implementation handoff. They were checked first; author results are not substituted for independent execution below. No fresh web research was performed because this assignment forbids network calls and provides the relevant recorded primary-source research.

## Findings, as classes

### R8-SOL-F1 — P2 — post-D storage contention reports a pre-D or invalid-request outcome

**Reproduced with real stores and real spawned SQLite peers; API reproduction uses in-memory ASGI, no socket.**

Locations: `src/image_correction/correction_jobs.py:1941`, `:1975`, `:2029`, `:2045-2057`; API mapping `src/image_correction/correction_jobs_api.py:1014-1019`. The new unconditional `AutoReferencePurgeNotCommittedError` mapping at `:2057` is the delta defect. Completion-marker exception leakage is an existing sibling exposed by the same required phase audit, not a separate unchanged-code blocker.

**Class/root cause:** revocation/drain phase is lost across idempotent marker publication and retry. The public purge commits the started marker, then its locked helper publishes that same marker again. `add_artifact` enters `_write_transaction` even when the immutable artifact already exists. Any BUSY in `_mark_auto_reference_purge` becomes `not_committed`, without considering a prior successful D or an existing started marker. The completion write is outside this translation and leaks `sqlite3.OperationalError`; the API then labels it an invalid request.

**Steps:** construct genuine automatic material with `prepared_at`, initialize a second real store before the barrier, and use pipe acknowledgements. A peer enters the real private `_handoff_reservation` and acknowledges B. Never wait for a successful D while B is held. Observe the parent's bounded BUSY refusal, release the peer by its controlled process exit, join it, then inspect the durable marker and attempt automatic use. For API cases, use a real composed runtime/store and the real `_revoke_owned_auto_references`, with a test-owned actor/ETag and `httpx.ASGITransport`.

| Sibling schedule | Observed | Expected |
|---|---|---|
| Public first marker commits D; peer acknowledges B before the helper's second marker attempt | `AutoReferencePurgeNotCommittedError`, `reason_code=not_committed`; durable state `started`; subsequent automatic dispatch refused | Drain-incomplete outcome with revocation already durable, or proceed without a redundant marker write. Never claim D was not committed. |
| Existing started marker from an interrupted/retry purge; peer B covers the next marker attempt | Same `not_committed`, durable `started`, automatic dispatch refused | Existing D remains authoritative; report revoked/drain-incomplete if draining cannot finish. |
| Both started-marker attempts succeed; peer B begins immediately before the completed-marker write | Raw `OperationalError('database is locked')`; durable `started` | Typed `revoked_drain_incomplete`, with recoverable unfinished disk drain. |
| Real API, second-marker schedule | HTTP 409, `{"error":"auto_reference_revocation_not_committed"}`, durable `started` | HTTP 409, `auto_reference_revocation_incomplete` |
| Real API, completed-marker schedule | HTTP 422, `{"error":"auto_reference_revocation_invalid"}`, durable `started` | HTTP 409, `auto_reference_revocation_incomplete` |

All five required-behavior assertions fail on the candidate. These are deterministic phase schedules; only the SQLite busy timeout bounds waiting. The peer's controlled exit is used to release B after observing refusal, not to manufacture or roll back the parent's committed D. No marker row, grant, lease or token was forged. In the three automatic-material cases, read refusal after contention was explicitly checked.

**Impact:** callers are told that revocation has not committed, or that their valid request is invalid, when authority is already irreversibly revoked. This violates D3 and the acceptance requirement distinguishing pre-D failure from post-D drain failure. It can misdirect retry and operational reporting. This review does not claim that automatic bytes escape or that a success-shaped purge result is returned.

**Minimal class fix:** make started-marker publication truly idempotent for an already validated durable marker; preserve whether D existed or this call successfully committed it. Translate subsequent ordinary storage contention/failure into the typed drain-incomplete result, including completion publication, while preserving first-interrupt precedence. Only a call that fails before durable revocation exists may use `not_committed`. Keep B arbitration and the nonblocking U attempt; no lock under L, new retry loop or egress owner is needed. Add real store/API tests for all three phases, rather than only injecting the desired exception types.

**Sibling sweep:** pre-D BUSY, post-D active-U conflict and successful completion pass the tracked peer/outcome tests. Second marker, existing-marker retry and completed marker fail the independent store probes; both externally visible API siblings fail. Both started-marker entry points delegate to the defective helper. Owner revoke and retention call the same public purge/purge wrapper and inherit the classification problem by source tracing; no unrelated retention suite was run. Completion leakage is recorded as a sibling, not another independent blocking finding.

### R8-SOL-N1 — P3 — a causal close regression retains a 100 ms scheduling guard

**Reasoned; no stress reproduction or product failure claimed.** Location: `tests/unit/test_auto_reference_a8_regressions.py:138-139`.

Class/root cause: a watchdog for thread scheduling is sized like a product deadline. After `finish_close.set()`, the test allows only 0.1 seconds for the closer to set `_sync_closed`, then asserts the flag. A correct closer scheduled later on a loaded runner produces a false test failure; the test is not checking a 100 ms product close guarantee. The candidate run passed.

Minimal fix: acknowledge the relevant close transition explicitly, or use the named test-only WAIT guard with an appropriate notification. Preserve the causal registration schedule. Sibling sweep: new peer/local registration probes generally use WAIT=30; the 0/1e-9 and 0.02 Images waits deliberately select the timeout semantics under test and are not this class. This P3 does not affect the verdict.

## Invariants and PM decisions

Statuses distinguish implementation evidence from unavailable platform or out-of-selection execution. A partially met row is not an additional defect unless a concrete finding is named.

File shorthand in this table: `access.py` is `src/image_correction/auto_reference_access.py`; `jobs.py` is `src/image_correction/correction_jobs.py`.

| Item | Status | Evidence and limits |
|---|---|---|
| I1: U -> B -> L; L leaf; B ends before invoke | met in inspected production paths | `access.py:362-384`, `jobs.py:2634-2694`; durable validation occurs before L; rollback/connection close precede transport. DB local-revocation-during-I/O and inventory leaf test pass. Marker L wrappers removed. No production B -> U or consumer mutex -> L found; Gemini capacity exception is I10. |
| I2: fresh durable predicates, closed readers, no validator writes | met | DB `Connections` instruments actual creation/SQL/close, thread identity and per-B serial; ordinary, lineage, preview and placement fixtures pass. Five ordinary and fourteen conditional cached-reader controls detect missing fresh SQL. Authorizer detects direct DML; stale connection control detected. No D2 stop condition found. |
| I3: local allowlist after durable reads and again after clock | met | `access.py:183-220`: origin, active scope, lease membership, registered active grant/dispatch owner and admission ancestors/group or exact dispatch thread. Clock and datetime comparison normalize before final local check. Eight tracked callback cases and three independent invalidation probes refuse; no SQL-bearing grant check/store door inside local(). |
| I4: immutable rows, hash-checked files, D then U deletion, unreadable marker refuses | met by source plus scoped storage checks | Append-only triggers retained; `read_artifact/_read_stable_artifact` verify identity/hash/containment; purge commits D before U/unlink. Malformed/unreadable marker errors propagate through the grant validator. New hardlink and existing replacement/path/integrity store checks pass. Exhaustive prior marker-corruption tests were not rerun. |
| I5: irreversible OPEN -> CLOSING, later automatic admissions dead, explicit behavior retained | partially met for full requested schedule execution | `admitted_threads.py:115-145`; sync/async Images, sync/async Qwen and visual close begin with begin_close. Five original registration schedules and generic repeated close/explicit plan control pass. Gemini has per-operation groups and no close API. Failed/concurrent drain and Gemini cancellation suites are referenced in the handoff but outside this reviewer selection. |
| I6: backing-terminal classification | met | `admitted_threads.py:185-254,301-363`; task/thread value/error/cancel copy lag and pending-at-expiry/terminal-at-resumption matrix pass. Real Images ordinary/tiny deadline controls pass. No admission revival. |
| I7: shared idempotent marker method, no L, one nonblocking U attempt | partially met | Both marker entry points delegate without L; U retains one nonblocking descriptor-lock try. SQLite arbitration works. Idempotence is incomplete operationally: a durable identical marker still requires a writer and can yield a false pre-D outcome (F1). |
| I8: one internal owner, no public permit/lazy byte reader; retries need new H | met in inspected paths | `_Release.handed` checked before and under L; reuse control refuses. Producer/accessor/task/transport inventory and eager plan representation pass. Sync/async Images, Qwen, Gemini retries call the shared release functions. Existing provider-owned buffer lifetime suites not separately rerun. |
| I9: originating-process binding and no child release of parent's U | partially met pending Linux execution | Scope/grant/lease/admission/group/store PID checks and exact thread object are present; `_auto_reference_lease` skips explicit unlock in a different PID. Windows spawned peers pass. Tracked Linux inherited-authority test skips on this host; active-B fork/child-unwind safety is not established by the no-B fork test. |
| I10: Gemini capacity permit allowed across H, never acquired under L | met by source | `gemini_editor.py:357` semaphore encloses admitted operation; gate obtains no capacity permit under L. This is concurrency admission, not a mutex-order finding. No Gemini provider/credential action run. |
| D1: authority at H, A8-11 allowed | met | Real peer revocation after hand_off yields one allowed send, post-dispatch refusal and no later dispatch. No SDK/socket-time guarantee asserted. |
| D2: B-bracket, fresh side readers, no read-view plumbing | met | Private zero-wait BEGIN IMMEDIATE, verified WAL; connection instrumentation and conditional controls pass. No cached current authority substituted. |
| D3: busy / pre-D / post-D outcomes | partially met — F1 | Gate BUSY is counted and preserved as handoff_busy; pre-D BUSY and active-U drain conflict pass. Duplicate/retry/completion BUSY phases are misclassified. |
| D4: completion means disk/artifact drain, no recall | met by source and selected outcomes | Completion marker follows unlink validation; H-before-D invocation is allowed. No inference about already handed buffers/remote copies. |
| D5: schema 7 -> 8, stop-all migration, actual SQLite recorded | partially met pending qualification | Both gates recognize migration; unknown/corrupt versions refuse; instance/history/rows preserved. Actual old process refuses next open. Documentation states quiescent upgrade and fixed-runtime release gate. Local SQLite 3.49.1 is unqualified; Linux/fixed-runtime runs not_run. |
| D6: injected aware clock, post-callback recheck | met | Eight callback/comparison variants pass; exact comparison suffix is local. Margin/clock residual retained. Independent scope/group/admission invalidation probes also refuse. |
| D7: backing-terminal wins, revoked token never revived, caller cancellation propagates | met for selected task/thread/Images evidence | Terminal-result matrix, immediate timers, pending-then-terminal and cancelled-running-thread ownership tests pass. Foreign-thread thread-work cancel probe passes; registration-context callback test passes. Cancellation-suppressing Images/Gemini variants are source-traced, not rerun. |
| D8: measured B occupancy and unrelated writes | met for bounded native fixture | Independent lineage run: B 83.18/81.44/77.99 ms; baseline writes 16.02/14.78/12.90 ms; contended writes 114.71/109.42/90.04 ms, all committed under configured 500 ms budget. No hoist triggered; no production fairness/throughput guarantee. |

## Acceptance, item by item

Abbreviations: A8=`test_auto_reference_a8.py`; REG=`test_auto_reference_a8_regressions.py`; DB=`test_auto_reference_a8_storage.py`; INV=`test_auto_reference_reader_inventory.py`. All are under `tests/unit`. S is the reviewer scratch root.

| Brief acceptance item, in original order | Status | Independent evidence / remaining work |
|---|---|---|
| 1. Five FIX-F1 schedules, async Images/Gemini variants, failed/repeated/concurrent close | partially met | REG visual-call/inline, sync Images and both Qwen registration schedules pass; A8 repeated close + explicit identity pass. Close state is monotone in source. Full async Images/Gemini failed/concurrent-drain variants were not run under the authorized selection; N1 concerns the sync test watchdog. |
| 2. R8-SOL-F1 callback family and R8-SOL-F2 real Linux fork | partially met | All eight callback cases pass, including comparison, lease/grant/owner. Three independent invalidation probes pass. Linux fork is tracked but skipped; spawned controls execute. No claim of Linux acceptance. |
| 3. Both process stores initialized before B; acknowledge BUSY then D | met | Peer ready acknowledgement precedes B; purge/locked-purge/generic-write/cancel matrix passes; reviewer phase probes use the same real readiness discipline. |
| 4. Actual connection lifetime/thread/store instrumentation; stale/cached conditional controls; authorizer | met | All DB oracle, cache, conditional, authorizer and stale controls pass. Actual close is instrumented. Store identity itself is validated by production and store tests. |
| 5. Distinct outcomes; complete means disk drain; B adds no rows/generation | partially met — F1 | Snapshot/busy counter, H/D and API injected-type tests pass; real phase tests expose missing post-D classifications. B rollback leaves meta/token snapshot unchanged. |
| 6. Migration/history/old process/future corrupt/crash/D restart/cleanup errors | met on Windows | DB migration/corruption checks and A8 crash/restart pass. Reviewer launched actual 71feac4 process, migrated with candidate and got old_refused. Rollback/close errors suppress sends; original KeyboardInterrupt preserved. Power loss not required or tested. |
| 7. Both D/H orders and C/H; A8-11 allowed | met for selected causal schedules | D-before-H refuses; H-before-D gives one send and later refusal; peer during B cannot commit D; callback/close C-before-H refuses. No wall-clock ordering inference. |
| 8. Self-BUSY and every inside-B connection closed | met | Forbid-write helper plus authorizer and actual close instrumentation; stale/cached negative controls pass. |
| 9. Local revoke while B holder paused in store I/O | met | DB threaded close completes while get_authorization is paused; final H refuses. |
| 10. Parent ETag/cancel; both purge paths/generic publication/retention/owner revoke under B | partially met for exhaustive writer-path execution | DB real parent cancel writer gets BUSY during B, commits after B, then child resolve refuses. Both purge entry points/generic writer tested. Parent state/ETag and retention/owner selector siblings share _write_transaction by source; exhaustive independent selector schedules not run. |
| 11. FIX-F3 task/future copy lag, observer APIs, pending->terminal, suppression, slots/buffers, owner-loop writes | partially met for full adapter lifetime execution | Task/thread matrix, timers, owner resumption, result/exception/cancelled, thread ownership and context pass; independent foreign-thread work cancellation passes. Images explicit result controls pass. Adapter cancellation-suppressing/handed-buffer suites were outside allowed selection. |
| 12. Explicit/off aeadc07 compatibility, twelve pins/ten profiles/T3/T5/frozen 6b | partially met | REG explicit deadline controls pass; explicit group-close plan retains identity. `git diff aeadc07..candidate` for golden/config tests and configs contains only three comments; parsed changed profiles equal base. Twelve pins/ten-profile/T3/T5 suites not run; 6b untouched. |
| 13. Pure Hypothesis + bounded real two-process driver; tracked attack table | met for bounded exploration | A8 pure 30-example/20-step model and real 4-example/6-step driver pass; handoff has A8/Gemini table. Small exploration supplements pinned schedules, not exhaustive proof. |
| 14. Measured B and unrelated write impact | met | Independent D8 run above; DB preview/placement instrumentation also executes in the main suite. |
| 15. Author 3-10 mutants/static checks; focused native Windows, Linux CI | partially met pending Linux/PM receipts | Author reports nine mutants and static checks; retained author scratch receipts are absent in the current worktree, so independent proof does not rely on them. Three reviewer mutants killed behaviorally; authorized scoped suites only. Static checks not rerun without suspicion; native Windows only, Linux CI not_run. |

## Pre-mortem catalogue and sibling sweep

The implementation table's named test mappings were checked against actual test bodies, not assumed from names. Scope limitations below do not invent findings in unchanged semantics.

| Gemini class / Astra attack | Replay / review disposition |
|---|---|
| 01 / A8-01 close-registration | Five original real-consumer regressions pass; monotone source closes the class. Failed/concurrent close execution limitation in acceptance 1. N1 P3 watchdog. |
| 02 / A8-02 ancestor/context/fork/thread identity | Callback ancestor/group cases, bounded state driver and exact thread/PID source checks; Linux fork skipped. No copied authority acceptance found on inspected path. |
| 03 / A8-03 cross-process D during final check | Real peer cannot commit D inside B; D-before-H refuses. M1 deferred reservation killed. |
| 04 / A8-04 writer bypass | Both marker paths and generic writer excluded; production retention/owner writers traced. No local L around marker SQL. F1 class is outcome reporting after D. |
| 05 / A8-05 second artifact/lineage mutation | Same database reservation excludes inserts; real parent cancellation tested with conditional validator under B. ETag/state/ambiguous-set siblings traced. |
| 06 / A8-06 stale/cached/version | Ordinary and conditional cache oracles, stale connection, old actual process and schema tests pass. No production cached-current claim found. |
| 07 / A8-07 path/DB/sidecar/use-lock aliases | Hardlink refusal and existing scoped store replacement/containment checks pass; sidecar link count checked too. Raw privileged sidecar replacement, unsupported filesystems and disk rollback remain unqualified. |
| 08 / A8-08 private connection ownership | Private connection, PID/thread owner; nested B fails; connection oracle verifies thread and actual close. Active-B fork/child cleanup not run. |
| 09 / A8-09 leaf lock/order | Local closer progresses during SQL; handoff local() has no SQL/store door or other authority lock acquisition. Invocations are outside B/L. |
| 10 / A8-10 clock/reentrancy | All eight clock/comparison invalidation pins pass and fail on base; independent direct invalidation controls refuse. Wall-clock rollback residual stays explicit. |
| 11 / A8-11 later revoke | Correctly allowed one committed invocation; later use refused. No finding based on SDK-entry timing. |
| 12 / A8-12 reuse/permit/retry | One-shot release reuse refused; inventory rejects producer/accessor aliases; retries source-traced through fresh shared gate. |
| 13 / A8-13 eager payload/lifetime | Eager byte leaves and clear-on-invocation-exit retained; ownership callbacks moved to backing completion. Existing full buffer-lifetime suite not rerun. |
| 14 / A8-14 backing completion/copy lag | Task/thread value/error/cancel and Images same-tick completion controls pass; M3 kills proxy-done regression. |
| 15 / A8-15 running/suppressing backing | Running thread proxy cancel keeps ownership callback pending; foreign-thread cancel preserves owner-loop proxy writes. Task suppression source traced; full adapter slot tests not run. |
| 16 / A8-16 crash/restart | B crash releases reservation, committed D persists restart; cleanup refusal tests pass. No power-loss or resend qualification. |
| 17 / A8-17 contention/outcome/budget | Gate busy and ordinary budget pass; post-D duplicate/retry/completion contention fails F1; D8 measured. |
| 18 / A8-18 explicit/off | Explicit deadline/group identity controls pass; configuration semantic comparison passes. Full golden/profile suites not rerun. |
| 19 / A8-19 producer/task seam | Complete INV suite passes including added exporter/alias/accessor/task/redirected transport controls. |
| 20 / A8-20 interruption/cleanup | Rollback/close failure suppresses invocation; first KeyboardInterrupt preserved. Cancellation/SystemExit broader combinations are source-reviewed, not extra stress probes. |
| 21 / A8-21 SQLite qualification | Actual 3.49.1 recorded; dependency doc correctly leaves release qualification pending. Primitive passes are not qualification. |
| 22 negation/removal | Unchanged keyword/negation path source and delta inventory; no scoped reason to claim new semantic drift. Existing semantic tests not_run. |
| 23 zero quantity | Same unchanged trusted count admission; existing semantics not independently rerun. |
| 24 unsupported/multilingual denial | Unchanged refusal path; no new extraction logic. Existing semantics not independently rerun. |
| 25 forged/cross-job carrier | Exact carrier/allocation/store/grant bindings retained by source; scoped inventory passes. Earlier full forgery suite not rerun. |
| 26 parent state | Fresh lineage state/cancel/ETag validation retained inside B; real cancel sibling tested. Additional state-transition probe not_run. |
| 27 Windows handle/locking | Real spawned peers, close_fds, crash release and actual old process pass. Native primitive evidence only. |
| 28 Linux active-fork handle | PID refusal source present; no-B inherited-context test tracked but skipped. No active-B/fork-unwind qualification claimed. |
| 29 validator write | Authorizer detects real DML even without helper; forbid-write patch proves inspected validator closure. |
| 30 connection leak | Connection subclass records close rather than __exit__; oracle demands all readers closed before B rollback. |

## Configuration audit

Changed YAML files are comment-only. Independent `yaml.safe_load` equality against `76a7a2c` succeeds for all three; each still has `busy_timeout_ms=5000`. AGENTS.md and CLAUDE.md are byte-identical. No profile value or material hidden default was introduced. Behavioral classification of refusal constants fails F1 even though their literal category is legitimate.

| Value/behavior | Configuration or authority source | Validation | Profile/example | Override/failure evidence | Literal class |
|---|---|---|---|---|---|
| Ordinary SQL wait, ms/seconds conversion | `correction.store.busy_timeout_ms`; existing store schema | Strict bounded positive integer; normal connection keeps configured budget | dev, linux-h200, correction.example, comment added | Scoped jobs test uses 321 ms; DB/D8 uses 500 ms and real contended writes; semantic YAML equality | configurable; 1000 conversion protocol-bound |
| Handoff wait zero and one BEGIN attempt | Internal admission policy | _connection(nonblocking=True), PRAGMA 0, no retry loop | Same three comments | Zero-wait oracle, nested B counter, real peer refusal, independent gate-busy probe, M1 | safety-bound |
| BEGIN IMMEDIATE / WAL / ROLLBACK, connection isolation | SQLite protocol | Fresh private connection, WAL refusal, owner check, rollback/close before invoke | Existing configured database | Connection oracle, crash, cleanup failure, M1 | protocol-bound |
| Schema 8 and accepted predecessor 7 | Store protocol in both gates/initialize | Unknown/corrupt refuses; explicit migration; instance/token floor retained | Dependency doc quiescent upgrade | DB/jobs migration tests; actual old-process probe | protocol-bound |
| handoff_busy and BUSY low-byte 0xFF | Refusal/SQLite protocol | Typed counted gate refusal; pipeline retains code | All automatic consumers | A8 busy count + DB pipeline; own busy control | protocol-bound |
| not_committed / revoked_drain_incomplete | Store/API protocol | Incorrect phase classification after an existing D | Same store/API | Tracked injected errors pass; five real-phase expectations fail F1 | protocol-bound |
| Origin PID/exact thread/grant/lease owner | Internal authority identity | PID checks, exact thread object, registered active grant owner | All automatic paths | Eight local pins, spawned peers; Linux fork skipped | safety-bound |
| OPEN/CLOSING/live/revoked/closed and membership | Operation lifetime | One-way begin_close under L; no reopen assignment | Consumer closes; Gemini per-call group | REG five schedules + A8 repeated/explicit control | safety-bound |
| Final now < deadline / post-callback suffix | Injected clock plus existing TTL/margin | Compare before last local recheck; no callback-bearing clock/comparison afterward | Existing reference profiles | Eight clock pins; M2; own invalidation probes | safety-bound |
| TTL and expiry margin | `correction.references.use_lease_ttl_seconds`, `expiry_safety_margin_seconds` | Existing strict finite/cross-field validation; no change or double subtraction added | Existing auto/off profiles unchanged | Source checked; full override/equality config suite not_run by selection | configurable, unchanged |
| Single link regular DB/WAL/SHM | Contained immutable storage trust boundary | lstat/link/junction/st_nlink checks before and after B | Existing store paths | Hardlink and scoped path/identity tests; privileged replacement unqualified | safety-bound; sidecar suffixes protocol-bound |
| Backing terminal, proxy cancellation, owner-loop settlement/context | Existing consumer lifetime/deadlines | done() uses backing; reconcile on owner loop; callbacks wait for backing | Existing consumer settings | Task/thread matrix, callback context/ownership, Images controls, foreign-thread probe, M3 | safety-bound |
| Purge disk-drain completion / one U try | Existing purge contract and file-lock adapter | D before U; no waiting on U while B held; completion after validated unlinks | Existing retention/store profiles | H/D and crash/restart; F1 exposes later SQL classification gap | safety-bound |
| Model family/variant/task/format/provider/path/endpoint | Existing schema, unchanged | No affected fields, wire format or artifact identity | Existing profiles | YAML/source delta; provider live not_run | configurable, unchanged |
| Device/dtype/RAM/VRAM/workers/concurrency/batch | Existing schema, unchanged | No resource settings added; capacity permit allowance is explicit | Existing profiles | Group/ownership source and selected tests; GPU not_run | configurable, unchanged |
| Geometry/steps/guidance/strength/seed/retries/deadlines | Existing validated editor schema | No material defaults/retry budget changes; H per attempted transport | Existing profiles | Explicit Images controls; retry source trace; broader configs not_run | configurable, unchanged |
| Retention cadence/cache/temp/output roots | Existing schema, unchanged | Containment/lifecycle paths retained | Existing profiles | Scoped store tests; all reviewer scratch local | configurable, unchanged |
| Synthetic bytes, peer exit 23, WAIT=30, step/example counts and fault injections | Tests only | Bounded CPU fixtures, causal acknowledgements | None | Main tests and probes; N1 short watchdog issue | test-only |
| Diagnostic strings, booleans, one-shot handoff assignment | Internal refusal/lifetime contract | Sanitized fixed messages; no payload logging added | None | Failure/cleanup/reuse controls | safety-bound |

No new artifact-bound identity is introduced. No source literal is treated as a hidden deployment choice. The unmodified service/backend dimensions are listed explicitly rather than assigned fictitious new override tests.

## Commands and results

W=`D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3`, S=`W/.tmp/review-a8-sol`, P=`D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.

Launcher set `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=W/src`, `TEMP=TMP=S/env`, `HYPOTHESIS_STORAGE_DIRECTORY=S/hypothesis`, `CUDA_VISIBLE_DEVICES=-1`. P ran with `-s -B`; parent and every copied-source/peer/old-binary child asserted exact import origin and disabled user-site/bytecode. pytest's `-o pythonpath` used absolute forward-slash paths; reviewer plugin relocated project_tmp below S. Every run used a unique S basetemp and S cache. Existing project test fixtures can derive a project root above their fixture directory, but all created artifacts remain inside reviewer S.

```powershell
& S/run.ps1 -TestArgs @('-q','-n','2','-o',"pythonpath=W/src",'-o',"cache_dir=S/pytest-cache",'--basetemp=S/pytest-main',
  'tests/unit/test_auto_reference_a8.py', 'tests/unit/test_auto_reference_a8_regressions.py',
  'tests/unit/test_auto_reference_a8_storage.py', 'tests/unit/test_correction_jobs.py',
  'tests/unit/test_auto_reference_reader_inventory.py', 'tests/unit/test_evidence_hash_scopes.py')
```

W/S substitutions above denote the actual absolute paths. Probe runs use the same launcher with `-q -s -n 0`, the same absolute pythonpath and separate S basetemp/cache.

| Actual selection/action | Result | Evidence class |
|---|---|---|
| Six requested modules, command above | **196 passed, 2 skipped, 159.00 s** | Windows CPU unit/contract, real SQLite/file-lock/process controls; no inference |
| S/test_review_probes.py, initial eight cases | **5 passed, 3 failed, 16.68 s**; failures are three F1 storage phases | Independent CPU probes |
| Additional actual API phases and lineage D8 selection | **2 reproduced F1 API failures, 1 D8 pass**; old-process harness initially failed before store setup | In-memory ASGI + native storage/measurement |
| Corrected actual old-binary probe, S/pytest-old-final | **1 passed, 4.27 s**; old schema 7 -> candidate 8, same instance/history/job, old next-open refusal | Real two-process migration control |
| S/control-launch.ps1 -Mode base: git archive 71feac4 src only; REG + eight callback pins + peer purge pin | **18 failed, 0 passed, 33.84 s**, all behavioral assertion failures, correct copied origin | Negative regression controls |
| S/control-launch.ps1 -Mode mutants, three exact one-replacement source copies | **3/3 killed**, details below | Focused copied-source mutation controls |
| S/audit.py | Three parsed YAML documents equal base; busy_timeout_ms remains 5000; AGENTS/CLAUDE bytes identical; pip 25.0.1 in canonical .venv | Static/CPU configuration check |
| `git diff --check 76a7a2c..61d3f4e`; `git diff --quiet HEAD -- src tests configs docs` | Passed; implementation bytes unchanged | Git inspection |

Counts overlap (especially the D8 rerun) and are not a unique-suite sum. Own probes total six successful cases and five reproduced F1 expectation failures after harness correction. The 18 base cases are negative controls, not candidate failures. All five original FIX-F1 registration cases, all four FIX-F3 timer/Images cases, eight callback cases and one cross-process purge case fail behaviorally on 71feac4 as claimed. It is not claimed that every new A8 test can collect or fail behaviorally on the old binary.

Harness corrections, not product findings: PowerShell -o bound to a common script parameter until arguments were passed as an explicit TestArgs array; scratch probes needed the existing tests/unit helper import path; first mutant match was narrowed from three BEGIN sites to the handoff site before any mutant run; actual old-binary fixture initially placed its database directly in its project root and hit existing parent-containment validation, then used nested .tmp/runs paths. No collection/setup failure is counted as a mutant kill, regression proof or implementation defect.

| Reviewer mutant | Changed risky line | Focused killing selector | Result |
|---|---|---|---|
| M1 | Handoff BEGIN IMMEDIATE -> deferred BEGIN only | A8::test_real_peer_cannot_commit_between_validation_and_handoff[purge] | Killed, 1 failure, 9.50 s; real peer can commit revocation and expected reservation/send behavior fails |
| M2 | Remove final local() check after clock/comparison | A8::test_reentrant_clock_rechecks_every_local_conjunct[admission] | Killed, 1 failure, 8.74 s; the selected local revocation escapes the final gate |
| M3 | done() returns proxy.done instead of backing.done | A8::test_cancelled_running_thread_retains_ownership_until_backing_done | Killed, 1 failure, 6.92 s; proxy cancel falsely reports backing done |

Exactly three reviewer mutants; no broad author-mutant replay. These sample the riskiest reported author targets independently. Author original result files named in the handoff were not present under .tmp/a8 when checked; their reported nine kills/static results are historical handoff claims, not hash-verified receipts in this review.

## Review coverage and not_run

| Dimension | Result / limitation |
|---|---|
| Correctness and authorization | Revised H contract enforced in inspected paths; no reproduced wrong-authority send. F1 is concrete incorrect purge reporting. |
| Concurrency and lock order | B/L separation, close registration, callback invalidation, parent writer and spawned schedules pass. No network under B/L found. Windows native only. |
| Storage/evidence binding | Schema/token/instance/append-only/path/hash checks and evidence import-closure suite pass; no trust in mere schema validity. Existing live evidence is not requalified by CPU tests. |
| Lifecycle/cancellation | Backing reconciliation and ownership controls pass; cleanup failures suppress invocation. Full provider adapter suppression/slot/buffer suites not rerun. |
| Configuration/literals | Three comment-only YAML changes verified; no new hidden material default. Refusal phase mapping fails F1. |
| External API/research | Reused supplied primary-source research at recorded versions; no invented library signature/device behavior. Fixed SQLite remains a release gate. |
| Secrets/security | Only named source/config/test/doc files inspected; .secrets never opened/searched/hashed/copied/staged. Test-owned synthetic data only. |
| Tests | Scoped 196 pass; 18 behavioral base failures; 3 killed mutants. Real-phase probes detect an error missed by manufactured-error API tests. N1 is a nonblocking watchdog risk. |
| Documentation | New dependency paragraph records schema/quiescent/fixed-runtime limits. Task handoff distinguishes unit/live/qualification and carries research/audit. Broader central-doc consolidation belongs to PM; no unsupported release claim. |
| Quality/performance | No editing/visual quality evidence. D8 is tiny-fixture interference measurement, not production fairness/throughput. |
| Git/scope | Candidate branch/commit verified. No existing tracked file changed; only requested report deliverable. No commit or push. |

**not_run:** Linux/Ubuntu CI, real fork (host skip), active-B fork/unwind, fixed-SQLite qualification, directory-link host control (host skip), full suite, author unchanged-mutant/static replays, unrelated semantic/negation/forgery/retention/golden/config suites, exhaustive async Images/Gemini suppression and handed-buffer variants, provider/network/GPU/model inference, visual quality, production performance/fairness and power-loss durability. Prior scratch probes now represented by tracked REG/A8 tests were not separately restored/replayed. Frozen 6b interfaces were not changed. No arbitrary private-memory forgery or privileged storage-replacement qualification is claimed.

## Reproduction core for F1

The scratch probe used real `peer_for` from A8 (ready acknowledgement after store initialization). This reduced core restores the first sibling without depending on logs:

```python
stored, _, prepared = prepared_at(tmp_path)
store = stored.store
original = store._mark_auto_reference_purge
with peer_for(store) as peer:
    state = {"calls": 0, "holding": False}
    def mark(*args):
        state["calls"] += 1
        result = original(*args)
        if state["calls"] == 1:  # The parent's first D is now committed.
            assert peer.call("crash-b") == "B"
            state["holding"] = True
        return result
    monkeypatch.setattr(store, "_mark_auto_reference_purge", mark)
    try:
        with pytest.raises(AutoReferencePurgeError):  # Fails: NotCommittedError.
            store.purge_auto_reference_images("job-1", reason="rights_revoked")
    finally:
        if state["holding"]:
            peer.send("exit")
            assert peer.process.wait(30) == 23
    assert store.auto_reference_purge_state("job-1") == "started"
```

The real probe captured the exception before the expected-type assertion so it also checked marker state and automatic dispatch refusal. Retry sibling: call original once before acquiring peer B, then invoke public purge. Completion sibling: wrap add_artifact and acquire peer B only for AUTO_REFERENCE_PURGE with completed marker data, immediately before calling original add_artifact. API siblings apply the same wrappers to a real composed runtime/store and send its real actor/ETag through ASGI; no synthetic error injection. All started peers are released/joined in finally blocks and streams/readers closed.

## Cleanup and handoff

All reviewer tool sessions finished; every real peer/old-binary child was joined and its streams/reader closed, and composed runtimes were closed in finally blocks. No service was started. No global process census or claim about other agents' processes is made.

Native PowerShell cleanup verified the absolute target was exactly `W/.tmp/review-a8-sol` and rejected reparse points before recursion. The separate removal invocation was rejected before execution by automatic approval review with **`blocked by policy`**. No alternate shell/tool deletion was attempted. **Space reclaimed: 0 bytes.** Read-only inventory: **1,918 files, 421 directories, 41,091,429 logical bytes** remain under that reviewer-owned scratch root. No reparse point was found. These are synthetic fixtures, copied-source controls/mutants, local caches and logs. The PM may remove that exact tree when policy permits; no inherited scratch, environment, model, user-evidence or running-task tree is authorized for deletion.

Small retained evidence: `.tmp/review-a8-sol-evidence.json`, **19,381 bytes**, SHA-256 `ba548e46a11010c3a01db017ab345613345050c4665e08aedbed5f37c4c59ef5`. It contains the environment/commands/counts, source-origin launchers, full independent probe sources, phase observations, D8 measurement and pre-cleanup log hashes. This is a review report artifact, not live model evidence. The Markdown report carries the essential results independently of scratch retention.

- **Current status:** REVIEW COMPLETE / FAIL; reproduced P2 phase-classification defect. Release qualification also remains pending but is not the reason for this implementation verdict.
- **What was already done:** one pass over the revised brief/delta/audit/catalogue; scoped native tests; original class regressions and behavioral base controls; independent phase/clock/cancel/migration probes; three killed mutants; configuration semantic equality and D8 measurement. Runtime/test/profile bytes are unchanged.
- **What the next agent must do:** PM merge this report with the independent Opus result and triage the whole F1 class before repair. Require real second-marker, retry-marker and completion-marker store/API regressions. Retain the fixed H boundary, post-clock suffix and monotone close; obtain Linux/fixed-runtime release evidence separately. Consider N1 without making it a release blocker.
- **What must not be repeated:** process-local-only durable ordering, snapshot-only close, proxy completion as backing exit, manufactured-error tests as proof of durable purge outcome classification, SDK-entry/remote-recall requirements, broad unchanged-suite/mutant replay, secrets/network/GPU/provider work, unrelated tracked edits, commit or push by this reviewer.

Lesson for PM consolidation: typed error handlers cannot prove phase classification if tests directly manufacture those types. Select the real phase boundary with a causal peer and assert both durable state and external result. This review leaves central lessons/status/context files unchanged as assigned.
