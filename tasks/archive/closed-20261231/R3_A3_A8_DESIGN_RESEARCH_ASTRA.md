> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 A8 design research: authority at automatic-reference handoff

Date: 2026-10-08. Decision-170c / 175d joint research round. Requested assignment: GPT-6 Astra, high effort. Research and design only; this is not implementation acceptance.

Inspected branch `r3-a3-20261007`, HEAD `0f52e0ca7148de39dee2e1eaa3441f03b7a3848d`; initially clean. The latest runtime remains **FAIL** for FIX-F1/F2/F3. A3 remains required. No runtime, test, profile, dependency, secret, model or evidence-manifest changes; no commit/push. Fable consultation, PM synthesis and Sol/Gemini design review are subsequent steps, not work claimed here.

## Decision proposed

Recommend **C5: use a short SQLite `BEGIN IMMEDIATE` transaction as the process-shared durable-authority arbiter**, combined with irreversible consumer-group closing and backing-operation completion arbitration. Reuse the existing long-lived use lease only for use/deletion exclusion. Keep purge's existing revoke-then-drain semantics. Do not introduce a renewable lease or timer-based lock stealing.

The reason to prefer the database over a new per-job mutex is concrete: `_check_auto_reference_grant -> _fresh_auto_reference_authorization -> resolve/_load -> _validate_review_binding` can reach lineage validation, which checks a **parent** job's ETag, state and cancellation (`reviewed_authorizations.py:1566-1575`). A leaf-job purge lock would leave that mutable authority outside its domain. A database writer reservation excludes all cooperating store writers, including parent-job mutations, without constructing and maintaining a second dependency-lock graph. All validation reads must use the reserved transaction; the full cost and contention must be measured before release.

**Dependency prerequisite:** the observed SQLite 3.49.1 is within the affected version range of the upstream WAL-reset bug (E21). Production qualification needs a PM-approved SQLite runtime containing the fix, with its actual loaded version verified. No environment change was made. This also affects evaluation of alternatives retaining the same WAL store; adding an application mutex does not establish immunity to checkpoint races.

This is a recommendation for the existing **handoff-commit guarantee**, conditional on the explicit boundary below. It does not prove that authority is still live when a later SDK coroutine starts, a socket writes, or a remote provider receives bytes. If those later events are the intended boundary, this design must not be accepted by relabelling its commit. None of the short-held local-lock candidates can atomically couple arbitrary provider I/O to local revocation and a continuously advancing clock.

The research record and implementation plan live here under the intermediate-attempt rule (AGENTS section 13, documentation once at acceptance). Central status/context/plan, notes/index and decisions should link the PM's synthesized decision once, after consultation; this draft does not declare a new approved policy.

## Research evidence

`inspected` means raw project/installed source inspection; `documented` means primary documentation; `experiment` means this run's CPU observation; `assumption` includes proposed contracts and deductions not yet implemented. Earlier reviewer experiments are explicitly attributed, not reported as rerun.

| ID / question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| E1: actual failures | [A7 fix Sol review](R3_A3_REVIEW_A7FIX_SOL.md), at HEAD, including complete reproduction cores | Raw report and probes | Five post-close registrations leak; two genuine child-process purge schedules leak; proxy settlement loses completed explicit Images results. Historical experiments corroborated by current source, not rerun here. | inspected; prior experiment |
| E2: accepted boundary / withdrawn design | [A7 task](R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md), Attempt 7, round-1 triage, fix brief/fix; [A7 Sol review](R3_A3_REVIEW_A7_SOL.md) | Raw | Lock-through-sync-transport withdrawn; per-read SDK timeout is not a total call bound. Copies after handoff are a declared limit; minimum-margin proposal remains residual. | inspected |
| E3: admission and result state | `src/image_correction/admitted_threads.py:28,80,93,110,170,249,267`, HEAD | Raw | One process-local RLock; no closed group state; timeout observes `_result`, whereas `_task` may already be done. | inspected |
| E4: release and consumers | `auto_reference_access.py:174,287,334,361,370`; Images `:923,1024,1096,1465,1501,1545`; Gemini `:398`; Qwen `:602,738,782,939,964,1022`; visual `:286,335,376`, HEAD | Raw | Five gate call sites; visual and identity converge on Qwen. Encoding precedes final check, handed buffers survive scope exit, transport runs after unlock. | inspected |
| E5: real cross-process authority | `correction_jobs.py:1581,1753,1816,1911,1930,2579,2922`; `correction_jobs_api.py:1021`; `reviewed_authorizations.py:721,766`, HEAD | Raw | Persistent descriptor use lock protects deletion; purge commits started marker before attempting it. Owner revoke helper is in **correction_jobs_api.py**, not the store module. Gate fresh-check traverses registry, artifacts and SQLite. | inspected |
| E6: linearization vocabulary | [Herlihy and Wing, Linearizability, ACM TOPLAS 12(3), 1990](https://cs.brown.edu/~mph/HerlihyW90/p463-herlihy.pdf) | Extracted primary paper, paraphrased | Specify an operation's atomic abstract effect within its invocation/response interval; real-time ordering of completed operations matters. A lock's name is not a proof that all participants share that point. | documented; application here is assumption |
| E7: Windows exclusive adapter | [Python 3.12 msvcrt](https://docs.python.org/3.12/library/msvcrt.html), current page 3.12.15; [Microsoft CRT `_locking`, MSVC 170](https://learn.microsoft.com/en-us/cpp/c-runtime-library/reference/locking?view=msvc-170), 2022-12-02; local `gpu_lease.py:118-149` | Primary pages and raw local source | `locking(fd, mode, nbytes)` uses current offset; nonblocking mode raises on conflict. CRT read-named flags do **not** provide shared locks. Existing adapter seeks to zero and locks one byte exclusively. | documented, inspected |
| E8: Windows shared/exclusive alternative | [LockFileEx](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-lockfileex), 2021-10-12; [UnlockFileEx](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-unlockfileex), 2024-02-22 | Primary pages, paraphrased | Shared/exclusive range locks and fail-immediately mode; BOOL status plus GetLastError. Zeroed offset/event in OVERLAPPED; matching unlock range. Close/process termination releases locks, potentially with delay. Inherited handles do not grant a child access to the locked region. | documented |
| E9: Linux primitive selection | [flock(2), Linux man-pages](https://man7.org/linux/man-pages/man2/flock.2.html); [fcntl_locking(2)](https://man7.org/linux/man-pages/man2/fcntl_locking.2.html), pages retrieved 2026-10-08 | Primary manual text | `fcntl.flock` wraps open-file-description locking, unlike traditional process-associated fcntl record locks. Separate opens contend; fork/dup shares a flock owner; release on explicit unlock or final descriptor close. Lock families must not be mixed. | documented |
| E10: descriptor inheritance | [Python 3.12 os, descriptor inheritance](https://docs.python.org/3.12/library/os.html#inheritance-of-file-descriptors) | Primary page | Python-created descriptors normally non-inheritable across exec; this does not prevent fork duplication. | documented |
| E11: SQLite arbitration and freshness | [SQLite isolation](https://www.sqlite.org/isolation.html), [transactions](https://www.sqlite.org/lang_transaction.html), [WAL](https://www.sqlite.org/wal.html), documentation retrieved 2026-10-08; local SQLite **3.49.1** | Primary pages and local version | WAL readers can retain old snapshots. BEGIN IMMEDIATE acquires write-transaction authority or returns busy; one writer at a time. Fresh reads inside an application mutex must not reuse an earlier transaction. WAL requires a same-host arrangement. | documented, inspected |
| E12: crash durability scope | [SQLite atomic commit](https://www.sqlite.org/atomiccommit.html); `correction_jobs.py:_connection/_write_transaction/add_artifact` | Primary page and raw project source | Database atomicity depends on storage assumptions; the project publishes artifact bytes separately from row registration. A lock does not make these two operations a transaction or prove power-loss durability. | documented, inspected |
| E13: cancellation / callback lag | Installed CPython **3.12.10**, `asyncio.tasks._PyTask.cancel`, `asyncio.futures._PyFuture.add_done_callback`; [Future docs](https://docs.python.org/3.12/library/asyncio-future.html), [Task docs](https://docs.python.org/3.12/library/asyncio-task.html) | Raw via canonical Python `inspect.getsource`, primary pages | Task cancellation calls its current waiter synchronously; done callbacks run later. Future is not thread-safe. Cancellation requests do not prove backing execution ended. Python fallback source alone does not qualify every C/alternative-loop schedule. | inspected, documented |
| E14: existing SDK contract | A7-fix research rows; installed package metadata | Reused source findings, versions verified | openai **3.13.0**, httpx **0.28.1**, httpcore **1.0.9**, google-genai **2.23.0** match earlier inspection. Eager bytes can still be serialized later; no aggregate transport deadline inferred. | inspected metadata; prior inspected source |
| E15: generative schedule testing | [Hypothesis stateful testing](https://hypothesis.readthedocs.io/en/latest/stateful.html), online 6.168.5; local **6.168.3**, `tests/conftest.py:22-29` and current interleaving tests | Primary page and raw tests | Rules/preconditions/invariants can generate and shrink state-machine sequences. Current 30-example property covers selected phases/events, not arbitrary process schedules; explicit per-test settings can cap explore profile. | documented, inspected |
| E16: clock limitation | [Python 3.12 time](https://docs.python.org/3.12/library/time.html#time.get_clock_info); `config.py:4712-4770`; registry `auto_reference_now` | Primary page and raw source | Resolution, adjustability and monotonicity are distinct. Config uses aware datetimes, finite TTL/margin. A fixed Windows scheduling tick is not evidence of the actual registry clock's error bound. | documented, inspected |
| E17: OS behavior observed here | Disposable `lock_probe.py`, appendix, Windows 11 build 26200, CPython 3.12.10 | Real local CPU processes, no doubles for locking | CRT exclusive contention, same-process separate-open contention, LockFileEx shared/exclusive matrix, post-exit reacquisition, non-inheritable descriptors all passed. | experiment |
| E18: trust model | This proposal, pending PM synthesis | Design | Same host/local supported filesystem; cooperating current-version processes; no hostile administrator, arbitrary memory access, raw DB writer or rollback to stale storage. Remote knowledge revocation matters only when incorporated into local authority. | assumption |
| E19: authority extends across jobs | `reviewed_authorizations.py:944-992,1566-1575`; `correction_jobs.py:1204,1262,2268,2922`, HEAD | Raw | Grant validation reaches mutable parent-job state/ETag/cancellation. Artifact sets can gain a second distinct binding through generic `add_artifact`. SQL writer exclusion covers both classes; per-leaf-job locking alone does not. | inspected |
| E20: SQLite arbitration primitive | Disposable `sqlite_probe.py`, appendix; Windows, SQLite 3.49.1 | Real local CPU processes, small synthetic table | A child's writer transaction returns SQLITE_BUSY while parent holds BEGIN IMMEDIATE; succeeds after release; next fresh reservation sees revocation. Read-only reservation plus rollback changes no rows. This is not the new project protocol. | experiment |
| E21: selected SQLite version caveat | [SQLite WAL-reset bug](https://www.sqlite.org/wal.html#walreset), official page updated 2026-08-25; [3.51.3 release](https://sqlite.org/releaselog/3_51_3.html), 2026-03-13 | Primary documentation | Upstream identifies a rare concurrent write/checkpoint corruption race affecting WAL releases through 3.51.2; fixes include 3.51.3 and backports 3.44.6 / 3.50.7. Local 3.49.1 is in the affected range. Not reproduced here; primitive success does not qualify durability. | documented; local version inspected |
| E22: Python SQLite invocation | [Python 3.12 sqlite3](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.connect), online 3.12.15; local 3.12.10 probe | Primary documentation and executed calls | `connect` returns Connection; timeout controls busy waiting. With legacy transaction control and `isolation_level=None`, explicit SQL BEGIN/ROLLBACK is used. `execute` returns Cursor; errors remain typed. Read-view lifetime cannot cross threads/processes by assumption. | documented, experiment |

## Root causes and the necessary linearization points

### FIX-F1: revoking members is not closing their namespace

`OperationGroup.revoke_all()` takes a snapshot of `_live`. `operation()` can register a live admission immediately afterward under the same lock. Visual's earlier `_closed` check and Images' later `_sync_closed` write live in different critical sections; Qwen has no corresponding public closed guard. Parent chaining cannot revoke a newly minted root. These are inspected facts (E1/E3/E4), not a missing extra check at one provider.

Required class repair: a monotone **OPEN -> CLOSING -> CLOSED** group state, with registration and OPEN -> CLOSING serialized by the same local authority lock. All children retain both their ancestor admission and their group's lifetime. CLOSING is already dead for automatic release; a failing/cancelled close cannot reopen it. The live set may support drain accounting but is not authority.

### FIX-F2: the wrong synchronization domain

Each process constructs its own `threading.RLock`. Process P can read purge=`none`, while process Q commits the real purge marker, and P then commits its handoff. The use lock does not prevent this: Q deliberately marks before asking for the use lock. SQLite serializes its own writes, not an earlier read followed by a Python assignment. Adding another unlocked re-read simply moves the race. These follow directly from E1/E3/E5/E11.

Also, `require_current()` is not a single bit read: it resolves authorization, review/bundle evidence and expiry. A new arbiter must cover **every permitted mutation that can falsify any final predicate**, not just the two visible marker calls. Content-addressed rows may be immutable while their set is mutable: adding a second review/bundle row can invalidate an exactly-one predicate. This writer inventory is an implementation acceptance gate, not assumed solved by the word "immutable".

### FIX-F3: publication of a result is confused with completion

Owned task -> proxy `_result` -> waiter is a chain of separately scheduled publications. The task can finish before the timer callback, while the proxy-copy callback remains queued. Checking only the proxy incorrectly declares a timeout. Thread work has an analogous completion-publication seam worth testing; only the task/Images defect is reproduced in the existing review. Do not interpret a cancelled proxy as a terminated worker.

### Minimal ordering model (common to Windows and Linux)

| Point | Atomic decision / required observer |
|---|---|
| **R**, registration | Bind operation to exact group, parent, dispatch owner, and originating process; registration after group closing is never live for automatic use. |
| **C**, local revocation | Group begins closing; operation/parent cancellation; dispatch exit; lease unregister. Each is a monotone local state change serialized with **H**. Cross-loop requests revoke the thread-safe authority first, then schedule loop-owned cancellation/drain. An async `close()` coroutine merely constructed but never run has not executed **C**. |
| **D**, durable revocation | The store transaction that makes a validated purge-start marker authoritative. Every process uses the same arbiter across this commit. A staged marker file without a row is not a successful **D**. |
| **H**, handoff commit | Complete encoded plan passes a coherent durable check and all local predicates plus the final clock sample. Ownership irrevocably moves to a one-shot invocation owner while both authority domains are excluded. |
| **T**, backing termination | Task/future actually reaches a terminal state, independently of its proxy callback. Owner-loop arbitration distinguishes terminal work from genuine pending work. |
| **X**, expiry observation | Wait timer observes backing completion: classify terminal first; otherwise revoke admission before waking the owner. A final owner-resumption check may observe completed work, without ever reviving the token. |
| **P**, purge completion | After **D**, deletion succeeds under the separate use lease and only then a completed marker is committed. It is not the revocation point. |

`R/C/H` need local serialization; `D/H` need a process-shared arbiter; `T/X` need backing-state arbitration plus safe cross-thread publication. `P` needs ownership exclusion, not a lock across network calls. A total order across unrelated jobs is unnecessary.

**Boundary:** **H** means transfer to an internal, one-shot transport-invocation owner, not socket delivery. It is immediately followed by the existing invocation path with no caller-visible payload/ticket or deferred retry queue. A scheduler can still preempt between **H** and SDK entry. Marking `handed=True` is meaningful only with that ownership contract; it must not become a reusable authorization token. Success after **H** remains subject to existing return/acceptance checks. Failure/crash after **H** never automatically replays the send.

**Time:** serialize the last clock sample with the relevant states; the abstract successful **H** can be at that sample. No encoding, DB work, await, logging hook or arbitrary callback follows the sample inside the commit path. A later physical write can exceed the deadline. A safety margin cannot bound arbitrary preemption. Keep ATK-PRO-05 as the recorded residual; do not impose the catalogue's unapproved 0.05-second floor or assert that all Windows clocks have 15.6-ms resolution. A monotonic elapsed-time cap can prevent wall-clock rollback extending a lease, but its introduction needs PM approval and explicit tests; it cannot solve remote receipt timing.

## Candidate designs

All candidates require the common group-closing repair and FIX-F3 repair described below. An interprocess lock alone closes neither. All keep automatic-reference retrieval; none replaces A3 with off mode. Explicit-only plans bypass the authority protocol, preserving their wire bytes, timeout result semantics and existing close/drain behavior. Off-mode profiles must create no new authority files and retain the existing golden outputs/configuration digests.

| Candidate | Exact authority guarantee | Ordering and failure | Cost / progress | Disposition |
|---|---|---|---|---|
| **C1S: shared handoff / exclusive purge gate** | No **H** after an earlier **D**, or after local **C**, for every protected subject; pre-**D** handed plans may continue. | Existing use lease **U** -> shared OS gate **G** -> fresh durable check -> local **L** -> **H**. Purge exclusive **G** -> **D**, release **G**, then try **U** to delete. Never upgrade shared to exclusive. | Parallel same-job final checks; extra shared-mode Windows adapter; no OS fairness promise, repeated readers can starve writer. No transport lock. | Conditional on complete dependency/writer closure (E19); unnecessary reader/writer complexity for currently exclusive per-job dispatch. |
| **C1E: exclusive short gate** | Same as C1S, with one **H** or **D** section per protected authority set at a time. | Same order, exclusive **G** for both; immediate conflict refuses automatic handoff. Failed purge gate acquisition reports not committed, never revoked/success. | One open/identity validation/try-lock/fresh check/unlock/close per protected job; no per-handoff DB write needed. Multi-job dependencies require additional ordered locks and writer participation. | Small primitive change, but E19 makes a leaf-job-only version insufficient; do not recommend without full dependency closure. |
| **C2: revoke-then-drain with handoff leases** | **D** prevents new reservations/commits; purge success additionally waits for every previously handed owner to terminate. | Under **G**, create reservation and recheck before **H**; **D** seals admission. Release **G**, wait for handoff owners, then **U**/deletion. Reservation is not **H** and cannot authorize later release without another gate pass. | Per-handoff ownership records/handles, crash recovery and bounded drain reporting. Existing **U** covers dispatch, not every detached transport lifetime. Deadline expiration alone cannot free a live owner. | Useful only if purge-complete must cover local handed-buffer drain; no recall at provider. Substantially more work. |
| **C3: refuse purge while handoff/use lease is held** | A successful **D** occurs only after all leased sends finish; future **H** sees new epoch. A refused purge has not revoked authority. | Sender holds **U** (or separate handoff lease) through invocation; **U** -> **G** -> fresh epoch -> **L/H**. Purge tries **U** first, then **G/D**, otherwise returns conflict without a marker. | Reuses exclusive primitive, few code changes, but slow/stuck transport can deny revocation indefinitely. A TTL must not steal the lock. | Provable narrower contract; changes current immediate invalidation and owner-revoke expectations. Not recommended. |
| **C4: sole authority/egress owner process** | Only owner can mint **H**; all close/revoke commands are ordered with it in one state machine. | Clients send opaque intents; owner serializes registry/durable commit and handoff; no SDK wait in command loop. One nonblocking leadership lock, private data access, durable restart state and fencing. | IPC, process supervision, queues, backpressure, protocol, migration. Owner crash fails closed. Leadership replacement must exclude old egress workers, not just restart owner. | Simplifies writer topology only if direct provider/purge bypass is structurally removed; not a small A8 fix. |
| **C5: SQLite transaction as arbiter (recommended)** | All durable changes are ordered by one DB writer transaction; **H** occurs while that transaction excludes writers and **L** excludes local revocation. | `BEGIN IMMEDIATE`, fresh reads using that **same** connection, then **L/H**, end transaction before invoke. Purge commits marker using a writer transaction. No nested store connections/transactions. | No new lock file, but database-wide writer reservation for each handoff and larger store refactor; busy failures refuse, WAL readers may continue. | Covers the concrete parent-job and artifact-set authority dependencies with an existing arbiter. Performance and connection-plumbing remain gates. |

### Platform, deadlock, failure and testing details by candidate

**C1S / C1E.** Linux: `fcntl.flock(fd, LOCK_SH|LOCK_NB)` or `LOCK_EX|LOCK_NB`; Windows: `LockFileEx` for shared mode, or existing `msvcrt.LK_NBLCK` for C1E. Use distinct persistent lock files for **U** and **G**, never unlink/replace a live lock object. Locking a pathname that can refer to two inodes/file IDs creates two authorities. Acquire through validated contained non-link paths; reject unsupported filesystem/topology and identity changes. Reopen per acquisition; no shared mutable file offsets or inherited handles. No upgrade, waiting for **U** under **G**, or consumer drain under **L**. Busy/refused operations release everything already acquired. Nonblocking acquisition avoids a lock-wait cycle; it does not ensure fairness or a hard disk-I/O bound. Tests: real two-process **D/H** permutations, thread-close permutations, same-process independent opens, competing jobs, reader/writer cases for C1S, crash at every commit phase, Hypothesis driver over these phases.

**C2.** Use the same short gate primitives, plus kernel-held per-owner lease handles or an authoritative owner registry with proven death recovery. Do not use a PID or expiry timestamp alone as ownership. `DRAINING` is durable and prohibits fresh **H** even after restart. A drain timeout returns incomplete, preserves the marker and retains ownership; it never unrevokes. No waiting while holding **G**, **L** or a DB transaction. Windows crash-release delay and Linux inherited descriptors can delay drain. Pending reservations need abort/cleanup paths; executed-but-unacknowledged sends are ambiguous and cannot be replayed. Test parent death with child still alive, cancellation-suppressing workers, stuck sends, repeated drain, stale reservations and reservation-to-handoff races. FIX-F2 still requires the final shared gate; a reservation count alone does not fix it.

**C3.** Use the existing exclusive Windows CRT/Linux flock lease and the C1E commit arbiter. All paths acquire **U** before **G**; never reverse that order. Purge cannot wait under **G**. Busy returns a distinct conflict; no success-shaped revocation acknowledgement. Deadlock is avoided by try-locks, but purge starvation is inherent during a live use. Tests must prove refusal leaves epoch unchanged, retry after real backing termination commits, and no failed purge is logged as successful rights revocation. This closes FIX-F2 by narrowing what a successful purge means, at the cost of changing product semantics. FIX-F1/F3 still need the shared repairs. Explicit inputs do not acquire **U**.

**C4.** Leadership can use Windows exclusive CRT/LockFileEx or Linux flock, with the same inheritance/crash caveats. Cross-process clients cannot directly open the authoritative store or invoke providers using automatic bytes; otherwise the architecture is merely another local gate. IPC must carry caller/subject/generation identities and bounded requests, never transferable raw-byte authority. A leader ID alone cannot fence an old provider worker; terminating/reaping or otherwise preventing old workers' future egress is mandatory before replacement. Purge and handoff command execution must not wait on each other or on transport callbacks. Test duplicate commands, lost replies, owner restart, stale workers, split leadership and cancellation before queue processing. FIX-F3 moves to owner result arbitration rather than disappearing. Existing independent service deployment rules still apply; a cross-host owner would require a separately specified authenticated network protocol.

**C5.** SQLite supplies platform file-locking through its VFS; do not layer incompatible fcntl record locks over SQLite files. Same-host database/sidecar integrity and filesystem support remain prerequisites. Every durable predicate must be read from the selected transaction, not helper connections that retain stale snapshots. No `add_artifact()` nested write transaction. Busy/commit failure refuses the operation; a handoff whose lock-release/transaction cleanup fails is classified ambiguous and never retried automatically. Database-wide writer starvation and unrelated-job latency need measurement. Tests: two real connections/processes, preexisting WAL read snapshot, writer busy, rollback/crash, queued close while DB work runs, explicit/off controls, and unrelated-job progress. FIX-F1/F3 remain independent.

**Primitives not to conflate (E7-E10).** Traditional POSIX fcntl record locks belong to a process and closing another descriptor for that file can release them; they are unsuitable substitutes for independent threaded acquisitions. Linux open-file-description record locks are another possible adapter but are not portable `flock` aliases. Linux flock has no deadlock detection; fork/dup retains the open-file-description lock, and close-on-exec is not close-on-fork. Windows CRT read-named flags equal their exclusive counterparts; use LockFileEx if shared readers are actually required. OS locks are coordination among participating processes, not a defense against raw DB writers, mapped-memory modification, or a privileged actor. Network-filesystem semantics require separate qualification; do not infer them from local Windows results.

## Recommended design: exact allowlist

This section is a proposed implementation contract (assumption/design), not observed implementation behavior.

A complete automatic plan may commit **H** **only if all** of the following hold together:

1. Its fields contain only supported, fully encoded, immutable wire leaves; every automatic leaf is bound to the exact job, bundle, blob digest, transform chain, allocation, authorization, route and consumer of one dispatch. Mixed subjects are refused; no partial-plan release.
2. A genuine registered dispatch/use/lease exists in the originating process. Its scope is active, lease identity registered and exact consumer binding intact. A copied context, matching thread identifier or serialized claim alone is insufficient. Existing direct-dispatch-thread admission remains only for that registered scope; child-process copies are refused.
3. Its operation and every ancestor are live, and every associated consumer group is OPEN. Missing admission is allowed only for the actual dispatch-owner path, never a new worker/task by default.
4. The exact store owns a fresh **B** (`BEGIN IMMEDIATE`) writer reservation on its validated database instance, with no preexisting read snapshot or outer transaction. Its connection is confined to the current process/thread; the store's long use lease **U** remains owned for dispatch and deletion exclusion.
5. Inside **B**, reads on that same connection verify the exact bound grant and complete purge state, including dependent parent jobs: no started/completed revocation, invalid marker, stale generation, replaced database, missing evidence, unsupported protocol version or failed read. All mutable durable predicates are transaction-backed; immutable artifact bytes retain their existing hash/identity checks and deletion exclusion. Uncovered external or mutable-file authority refuses qualification.
6. With **B** still held, acquire local **L**, recheck the local states, take the trusted final clock sample and require `now < lease.deadline` (margin already applied by registry). Recheck local state after an injectable clock call; allow no arbitrary reentrant mutator inside production commit. No post-sample expensive/fallible work can justify a second, later authority claim. SQL/store calls are forbidden while **L** is held.
7. Exactly one internal invocation owner takes the prepared plan. No public `hand_off()` result, reusable permit, retry ticket, lazy reader, generator or detached unowned buffer can escape. After ending **B**, invoke through the existing five gate sites; each application-level retry constructs a new release and passes a new **H**. SDK-internal retries remain disabled where already required.

Failure of any conjunct means no invocation for that plan, complete owned-container cleanup, fixed non-sensitive refusal, original interrupt precedence and retained backing ownership. Clearing Python containers releases references; it does **not** cryptographically erase immutable byte/string copies or remote data.

### Gate/marker protocol and lock order

Notation: **U** existing per-job use descriptor lease; **B** SQLite writer reservation; **L** process-local authority RLock. Consumer locks (condition, visual lock, asyncio close lock) are outside this graph. **G** is used only in the file-lock alternatives above.

```
automatic release:
    prepare/encode while dispatch owns U
    open validated fresh connection; try BEGIN IMMEDIATE without busy waiting
    busy -> refuse before H, no hidden retry
    validate all durable predicates on this connection, with no L held
    with L:
        check local identity/liveness; sample clock; recheck local state
        commit H: move plan to one-shot invocation ownership
    end read-only reservation with ROLLBACK; close connection
    invoke/await transport with no B or L held
    clear invocation-owned containers only after backing use ends

purge start:
    validate caller/subject; prepare fixed marker
    enter existing bounded write transaction B, with no L held
    revalidate marker/owner preconditions; commit D
    release B
    try U once; busy -> revoked_but_drain_incomplete
    delete validated files, write completed marker only after complete drain
    release U
```

Both marker-producing paths (`purge_auto_reference_images` and the locked helper) must delegate to one idempotent store marker method and stop holding **L** through `add_artifact()`. Generic SQL marker registration is automatically ordered by **B**, but must still enforce subject, media type and valid marker payload. A staged file without its row is not **D**. Preparation may remain outside **B**; revalidate ownership/ETag preconditions in the mutation transaction where the API requires them. Completion-marker commits and other store writes use ordinary SQLite writer exclusion. No writer may acquire/wait for **U** or **L** while retaining **B**.

Allowed nesting: **U -> B -> L** for handoff; **B** alone for purge-start; **U -> B** during deletion/completion. The reservation remains held during **L/H**, but no SQL, filesystem call or connection cleanup runs inside **L**. Never **L -> B**, **B -> U**, consumer-lock -> **L**, or network I/O under **B/L**. Local cancel/close uses **L** only, releases it, then drains under the consumer's own locks. This keeps synchronous cancellation independent of SQLite/fsync latency. Do not simply wrap the existing `_check_release()`: split durable validation from the final local commit and ensure nested readers borrow the explicit transaction instead of opening new snapshots.

Use a narrowly scoped store API such as `handoff_authority_snapshot(use)` (proposed), with a private connection-bound read view passed through registry validators. Read methods borrow this view and never close or commit it. No ContextVar carrying a raw connection is propagated to workers; enforce exact store/process/thread identity. Existing call sites without a view keep their behavior. The handoff reservation is read-only at the application level: end it with rollback, not `_commit_write`, so it neither advances store commit generation nor fabricates a durable handoff receipt. Refuse nested use from inside an unrelated transaction. Failure before **H** refuses; failure during release/rollback after **H** suppresses invocation and reports an uncertain local handoff outcome, never a retryable provider success.

The handoff path opens its private connection with `timeout=0, isolation_level=None` and keeps `busy_timeout=0` through validation and `BEGIN IMMEDIATE`: one nonblocking admission attempt is a safety policy, not a hidden configurable delay. Ordinary store/purge writes retain their existing validated `busy_timeout_ms`. No retry loop is added. If PM wants waiting admission, that is a separate explicitly configured policy. A purge whose transaction times out before **D** returns not-committed; an active **U** after **D** means revoked but drain incomplete. These states cannot share a success-shaped acknowledgement.

The boundary is a **local short critical section**, not a real-time guarantee that filesystem calls finish quickly. SQLite busy timeouts bound lock-contention waiting, not all storage latency. A hung disk may stall a holder of **B**; other automatic acquisitions fail closed and local **C** can still finish. If a strict end-to-end authority-operation latency is required, it needs an owned cancellable process boundary and separate design/configuration; do not claim nonblocking lock admission proves that latency. Full grant validation can be expensive; benchmark its bounded metadata reads before optimizing, and never substitute a cached validation result whose authority has not been pinned.

**Proof sketch:** if **D** commits first, the next successful **B** snapshot observes its marker and refuses **H**. If handoff obtains **B** first, no durable writer (including a parent-job mutation) can commit before **H** and release of **B**. Locally, **C** before **H** makes the final predicates false; **C** after **H** addresses an already-handed owner. Group monotonicity covers even registrations after **C**. FIX-F3 is orthogonal: terminal backing state is observed directly, so callback delay cannot change its classification. Each argument depends on the explicit allowlist/trust/boundary assumptions, not on an assertion that transport entry is atomic.

### Durable mutation coverage, restart and versioning

- Trace every write reachable from owner revoke, expiry/retention cleanup, normal job cleanup and the future 6b notice consumer. SQL commits already participate in SQLite writer exclusion; remove remaining local-lock -> SQL paths. Retention still processes stored references when current mode is off or the references block is absent.
- Predicate inventory: purge marker set (`auto_reference_purge_state`), authorization index/payload (`resolve/_load`), exactly-one review/auto-bundle artifact sets (`_stored_review_binding`, `_artifact_bytes`), and lineage parent ETag/state/cancel (`:1566-1575`) are read under **B**. Fixed configuration and registered allocation are process-owned; lease/group/scope are checked under **L**; time uses the final sample. Hash-bound evidence files retain stable-file validation; any file mutation not prevented by the use lease or immutable-publication contract remains a blocker. Thus the proposal explicitly covers the inspected cross-job DB dependency without assuming it immutable.
- Existing irreversible purge state can act as a one-way epoch: `unrevoked -> revoked`; no numeric counter is needed while regrant/reset/job-ID reuse are prohibited. Fresh marker validation is the authoritative read. If regrant becomes a requirement, introduce a persisted monotone generation and bind it everywhere; an unlocked integer read or atomic rename alone cannot fence a later provider call.
- All participating processes must run the protocol. Prefer a store schema/protocol upgrade (current store schema 7) with stop-all-old-processes migration and a per-open incompatibility check. A startup-only flag cannot eject already-running old code. No hot rolling upgrade or automatic lock-file deletion. Migration under quiescence must prove no active dispatch.
- **B** protects cooperating SQLite writers, not hostile storage replacement. Validate database/root/store instance and SQLite sidecar containment through the existing store checks. Keep the existing **U** lock object persistent and reject link/identity changes. No new authority lock file or lock-file epoch is needed for C5.
- Crash before **D**: purge did not commit; report no success. Crash after **D**: reopening refuses handoffs and resumes deletion. Crash after **H**: request outcome may be unknown; no automatic replay. Missing/corrupt authority state fails closed. Process-crash recovery is in scope; power-loss durability of SQLite plus separately stored artifact bytes needs separate qualification.

### Irreversible group closing and explicit-input compatibility

`OperationGroup.begin_close()` under **L** changes OPEN to CLOSING once. Admissions retain a reference to their group as well as the existing parent chain; `live()` checks both. Creating an operation after closing yields an already-dead automatic admission, or a typed refusal **only on automatic paths**. A generic unconditional `operation()` exception would regress explicit Qwen paths whose base lifetime behavior differs.

Every consumer close calls `begin_close()` before drain, including failed/repeated close. In-flight and later admissions are dead independent of `_live` enumeration. There is no reopen; a newly constructed consumer has a new group. Normal per-operation completion does not close the group. A separate `revoke_current()` operation may remain for non-terminal batch cancellation, but consumers must not use it for close.

Cross-loop calls use a small synchronous thread-safe revoke/closing primitive; loop-bound futures, events and SDK closes still run on their owning loop via thread-safe scheduling. Calling arbitrary asyncio objects directly from another thread is not part of the contract. Tests must distinguish the existing review's scheduling device from a promise that all client methods are cross-loop safe.

### FIX-F3: backing state, observation and ownership

Add an internal backing-terminal observation/settlement hook for both task-backed and concurrent-future-backed work. On the owner loop, before deciding expiry, reconcile a terminal backing operation into the proxy **synchronously and idempotently**, including exception/cancellation, rather than waiting for its queued copy callback. No concurrent thread mutates an asyncio Future.

At timer dispatch: if backing is terminal, settle/return done; if genuinely pending, revoke before waking the owner. At owner resumption, preserve the base `asyncio.wait` done-state behavior by checking backing again. If it has since completed, report terminal and consume it; **never reactivate admission**. Distinguish caller cancellation (which must still propagate) from a timer observation. Do not retroactively apply a new strict wall-clock completion SLA to explicit inputs.

Execution ownership must remain until backing termination, even if caller-facing proxy is cancelled or times out. Separate observer settlement from ownership/drain notification; every callback fires at most once and every exception is retrieved once. Retain cancellation-suppressing tasks and running threads, slots and handed buffers until their real termination. Asyncio result changes happen on one loop; concurrent-future terminal observation is thread-safe but can race with a timeout, so tests cover both observable orders. This is a lifecycle repair, not permission to stop threads unsafely.

## Keep, rewrite and implementation plan

### Retain

- Carrier-only `AutomaticReferenceImage` / `ReferenceWireValue`, transform provenance, private reader, exact descriptor/digest checks, eager whole-plan encoding, owned-container cleanup and explicit-bytes refusal.
- Registry allocation/subject/route/authorization binding and non-nested use dispatch. Keep the existing descriptor **U**, artifact retention, started/completed markers, rights-versus-job-ended distinction, keyset retention scan and reply evidence.
- The five gate call sites and visual/identity convergence on Qwen; provider wire formats, budgets, retries, explicit/off-mode behavior, T3/T5 interrupt/error rules and 6b frozen interfaces.
- Tests for store one-door access, authority forgery, expired encodings, multi-field cleanup, transforms, retry revalidation, logging refusal, source inventories, retained outputs, no-network off mode and provider contracts. These remain valuable even though previous green runs did not prove process ordering.

### Rewrite / extend

| Module / interface (proposed names are not existing APIs) | Planned change | Approximate runtime LOC changed/added |
|---|---|---|
| `admitted_threads.py` | Monotone group state/group binding; `begin_close`; backing-terminal reconciliation and ownership-aware callbacks; process-origin refusal for authority contexts. | 100-180 |
| `correction_jobs.py`, private transaction-bound read view | `handoff_authority_snapshot`, nonblocking writer reservation, view lifetime/process/thread identity, no nested transaction or handoff DB write. Reuse SQLite; no new OS adapter/module required. | 100-180 |
| `correction_jobs.py`, `correction_jobs_api.py`, `reviewed_authorizations.py` | Validator read-view plumbing including parent jobs; remove **L** around SQL marker writes; exact refusal/result states, migration/version refusal. Audit every read and mutable-file dependency. | 180-350 |
| `auto_reference_access.py` | Split durable/local checks; **B** ownership; one-shot internal commit; cleanup state synchronized without disk work under **L**. | 60-120 |
| Images, Qwen, visual, Gemini consumers | Close call changes; inspect result/detached ownership; no duplicated gate checks. Gemini has no shared public close today. | 30-80 |
| Scope manifests / docs / profiles | Inspect four existing hashed scope lists (`qwen_image_evidence`, `flux_reference_projection`, `qwen21_qualification`, `images_edit_served_evidence`); keep transitive store/admission scopes complete. No qualification rebinding without rerun. | Small, measured at implementation |

Estimate: **470-910 runtime LOC**, **600-1,000 focused test LOC**, roughly 8-11 runtime files plus test/scope/docs files; **4-7 engineering days** including cross-platform focused tests, before independent review. This is planning uncertainty, not a deadline promise. A C1 multi-job writer redesign, stronger egress boundary or C2/C4 ownership service would expand scope substantially. No tests/runtime were changed to validate this estimate.

Implementation sequence:

1. Fable challenges boundary/proof; PM chooses contract, contention response, migration and approved SQLite runtime with the WAL-reset fix. Sol/Gemini review the synthesized design. Copy the task template/configuration impact into implementation brief before code. No agent mutates the canonical environment without the separate PM-approved dependency change.
2. Enumerate mutable durable predicates/writers, process topology and supported local filesystems; resolve multi-job dependencies. Specify exact error/API behavior before implementing locking.
3. Add group closure and backing-state regression tests from E1, then repair those classes independently of store changes. Preserve explicit-input controls against `aeadc07` where appropriate.
4. Add the explicit transaction-bound read view, nonblocking BEGIN IMMEDIATE admission and fresh-snapshot/process-lifecycle tests. Audit every reader reached by grant validation; no helper opens a side snapshot or mutates the DB.
5. Remove local-lock/SQL inversion from marker commits and integrate **B** validation plus short **L/H**. Inventory forbidden lock nesting and all producer/consumer paths; no SQL work under **L** and no transport under **B**.
6. Add actual cross-process schedules and state-machine driver, migration refusal, crash/recovery and writer-coverage negative controls. Run the focused matrix below on Windows and Linux.
7. Self-review; 3-10 changed-line mutants; required static checks and hash-scope tests. Update central docs once at acceptance; retain source-qualified vs live evidence boundaries. No provider/GPU run is implied by design acceptance.

### Test strategy and existing tests to change

All entries below are **planned, not_run in this research job**. Existing Sol observations are evidence of old defects, not passing tests for the new design.

| Class / tracked home | Required observable assertion |
|---|---|
| FIX-F1, `test_auto_reference_linearization.py` | Port five E1 registration probes plus async Images/Gemini applicable variants. Close before registration, between state read and registration, after registration/before worker creation, during encode and after **H**. A child of a closed group can never be live. Failed/repeated/concurrent close never reopens. |
| Existing `test_operation_group_revokes_children_and_marks_normal_completion_closed` | Currently explicitly expects a new live operation after `revoke_all`. Split into `revoke_current` compatibility if retained, and irreversible `begin_close`; change consumer-close tests to the latter. Do not silently change the test's meaning. |
| FIX-F2, new process-authority test module plus `test_auto_reference_release_gate.py` | Parent/child open real same store. Pause after durable read and before **H**. Child purge cannot commit while **B** held (bounded busy or eventual commit after release), or commits **D** first and parent refuses. Record **D**, **H**, invocation separately using barriers/pipe acknowledgements, not wall-clock ordering guesses. Repeat for Images sync/async, Qwen sync/async, Gemini, visual and identity with labelled transports. |
| Current `test_revocation_racing_the_final_check_is_linearized` and handoff property | Retain before/after properties but remove assumption that purge necessarily blocks on a process-local lock. Assert allowed histories (busy/refusal or ordered commit), not a fixed send count under uncontrolled contention. Never wait for child purge success while intentionally holding **B**. |
| Durable writer inventory | Attempt generic marker insert, both purge helpers, owner revoke, retention, job cleanup, malformed marker, second binding artifact, lineage-parent cancellation and future notice path. All SQL commits excluded by **B**; malformed state refuses. Source scan supports, not replaces, real writer tests. |
| FIX-F3, admitted-operation tests + `test_openai_images_editor.py` | E1 zero/tiny-positive timeout and ordinary .02 delayed-tick case against base semantics; task terminal while copy queued; backing exception/cancel; pending timer then completion before owner resumes; cross-thread future terminal while loop busy; cancellation suppression; closed loop. Never duplicate settlement, lose first interrupt, release slot early or resurrect admission. |
| Ownership / release gate | **H** -> pause -> close/purge/clock advance -> invocation: record this as allowed **only** under chosen commit boundary. Buffer intact until backing returns; post-**D** result rejected. Encoding/refusal/transport failure paths clear owned containers without modifying explicit inputs. |
| OS and migration | Windows CRT exclusive conflict; Linux flock conflict; separate opens in one process; abrupt death; inherited/duplicated descriptors; reject forked authority context; lock unlink/replace/junction/symlink; unsupported/foreign filesystem; old schema/process version; stale DB snapshot; no PID/TTL stealing. Native tests on both OSes, not patched `sys.platform` alone. |
| Deadlock / progress | Another thread can revoke local authority while **B** holder is paused in store I/O; no **L** retained. Purge holds no **B** while waiting/draining **U**. Different jobs' DB sections serialize briefly, while transport invocations overlap. Bound/report busy outcomes under contention; measure reservation occupancy and unrelated-job effects, never infer fairness. |
| Golden and sibling coverage | `test_auto_reference_off_golden.py` (12 pins and ten profiles), config/one-door/use-guard/consumer-lifetime/release-gate/reader-inventory/revocation/artifacts/execution suites; Images/Qwen/Gemini unit contracts; `test_evidence_hash_scopes.py`. Include callers affected by ownership APIs. |
| Mutants | Remove group check; replace BEGIN IMMEDIATE with unreserved read; end **B** before final local commit; use stale/side snapshot; proxy-only timeout; release ownership on proxy cancel; permit reuse; omit parent-job validation. Select 3-10 changed-line targets; <=2 workers, focused tests. |

**Hypothesis plan:** a `RuleBasedStateMachine` with group state, scope/lease state, durable revoked epoch, prepared/handed/released plan, backing state and observer state. Rules: register, admit child, prepare fields, acquire gate, read durable, close/cancel, commit marker, sample deadline, commit handoff, invoke, finish backing, deliver copy, fire timer, exit scope, release handles, crash/reopen. Preconditions encode real lock exclusion, not hoped-for ordering. Invariants: every **H** has every allowlist conjunct; **D < H** prohibits **H**; group never reopens; completed backing cannot be reported pending merely due to copy lag; no slot/buffer ownership lost before backing termination. Shrink event sequences, then execute them against real components with test-only barriers. Pin E1 schedules so sampling cannot omit them. Separate a bounded two-process driver from a pure model; a correct model alone proves no implementation behavior. CI uses repository profile; explore must not be accidentally limited to 30 examples by a decorator. Hang watchdogs are named test-only bounds, not product deadlines.

## Configuration impact and audit

**Actual impact: none.** This job writes only this Markdown research record and disposable CPU probes. No configured behavior or runtime literal changed. Recommended C5 adds protocol/safety state and a nonblocking handoff admission path, not model, device, provider or capacity settings. The deliberate zero-busy-wait handoff policy is separately audited below; ordinary store writes retain their configured budget. No minimum margin, polling interval or retry default is silently added.

The future implementation audit below must be completed with actual test results before acceptance. Proposed error names/interfaces are design notation until the PM fixes the contract.

| Value / behavior | Schema / configuration path | Validation and example/profile | Required override or failure test | Literal class / current evidence |
|---|---|---|---|---|
| Model family, variant, task, format; provider, endpoint, model paths | Existing provider/editor/Qwen settings, unchanged | Existing selected profiles; no new service in C5 | Existing contract controls; no new combinations advertised | configurable; unchanged, not_run |
| Device topology, dtype, RAM/VRAM, batch, workers/concurrency | Existing execution/provider settings, unchanged | No new pool/warm worker; independent jobs remain overlapping | Parallel-job/transport-overlap controls | configurable; unchanged, planned |
| Geometry, steps, guidance, strength, seed | Existing editor settings, unchanged | Existing profiles | Golden request/plan controls | configurable; unchanged, not_run |
| Database and artifact root / use-lock location | `CorrectionStoreSettings`, `correction.store.database_path`, `.artifact_root`; `config.py:4426` | Existing containment/identity; `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/correction.example.yaml`; no new authority file | Nondefault in-root store; outside/link/junction/replaced DB/use-lock refusal | paths configurable; existing lock basename protocol-bound; planned |
| Ordinary DB/purge contention budget | `correction.store.busy_timeout_ms`, `CorrectionStoreLimits` | Strict integer >0 and <=60000, existing profiles (5000); honored outside new handoff try-admission | Nondefault write/purge busy bound and cleanup; no claim this bounds all disk I/O | configurable; inspected, planned |
| Lease TTL | `correction.references.use_lease_ttl_seconds`, `CorrectionReferenceSettings` | Positive finite, existing maximum and TTL > margin; above profiles (300.0) | Retain nondefault TTL tests and gate expiry | configurable; inspected, not_run |
| Margin / deadline comparison | `correction.references.expiry_safety_margin_seconds`; registry-derived lease deadline | Finite >=0; profiles (1.0); subtract once; no new Windows floor | Nondefault/equality/encoding-crosses-expiry; clock rollback separately proposed | margin configurable; strict comparison safety-bound; residual acknowledged |
| Transport retries/deadlines | Existing Images `request_timeout_seconds`, Qwen `timeout_seconds`, Gemini runtime settings and `correction.cloud_budget.max_safe_transport_attempts` | No retry expansion or altered defaults | FIX-F3 base controls; each retry needs new **H**; slow sync call holds no authority lock | configurable; planned |
| Retention retry scheduling | `correction.references.retention_sweep_interval_seconds`; existing maintenance path | Existing finite (0,60] setting; no gate spin loop | Nondefault sweep; pending purge reaches later job; mode off still drains stored material | configurable; planned |
| Handoff authority acquisition | Separate private read-view admission, no user wait setting: one BEGIN IMMEDIATE attempt with busy timeout zero | Safety policy of non-waiting auto-reference admission; document distinction from ordinary store timeout in profile comments; no sleep/backoff | Busy -> no handoff; nondefault ordinary store timeout still honored; precommit purge busy differs from postcommit drain busy | safety-bound; proposed, PM approval needed |
| Group states, one-shot handoff, crash ownership | No user override | Monotone states and no lock stealing/reopen | Close-registration/backing/crash schedules | safety-bound; proposed |
| Existing use-lock OS range/mode/identity | Existing adapter: byte zero/length one on Windows; whole-file flock Linux | C5 does not change OS lock primitives; SQLite owns its VFS locking | Native use-lock/process tests; new SQLite two-process schedules | protocol-bound; experiment subset |
| Store version / one-way purge epoch / fixed refusal codes | Store schema/protocol, PM to assign version | Unknown/incompatible rejects; no job identity reuse/regrant | Old-process/migration/corrupt-marker tests | protocol-bound (version/codes); safety-bound (irreversibility); planned |
| SQLite runtime compatibility | PM-owned Python/SQLite dependency profile and `docs/dependencies-and-environments.md`; actual `sqlite3.sqlite_version` | Require an approved build containing E21 fix; this research changes no manifest/environment and does not assume pip replaces Python's linked SQLite | Version capture in both native-platform runs; refuse an unqualified deployment; old 3.49.1 probe is not release qualification | safety-bound compatibility requirement; pending PM dependency decision |
| Cache/temp/output directories | No new runtime cache/output | Existing contained roots; research scratch `.tmp/a8-research/` only | Scratch containment and cleanup; no global cache | configurable runtime roots unchanged; research paths test-only |
| Probe constants and synthetic files | Probe-only 30-second watchdog, exit 23, empty lock file, two-row SQLite table | No provider data, imports asserted | Eight lock observations plus SQLite exclusion/freshness controls | test-only |
| Blob/transform digests and exact identity | Existing bound descriptors/evidence | No hardcoded fixture answers or new model identity | Existing binding/transform tests retained | artifact-bound; unchanged |

Alternative-specific additions would need another audit: C1S/E authority-file identity and dependency lock set; C2 drain/lease ownership and timeout policy; C4 owner protocol endpoint, queue capacity, IPC/deployment, restart/stop budgets. None is approved through this table. Off-mode serialization must remain identical even if store protocol migration is introduced; do not conflate wire/config digest compatibility with on-disk schema compatibility. Explicit-only transports bypass **B**, but their ordinary store writes can experience existing busy-timeout failures more often due to other automatic jobs: this is a real C5 contention cost to measure, not an unchanged-throughput claim.

## Reviewer attack list for C5

| ID | Attack / counterexample to attempt | Expected result |
|---|---|---|
| A8-01 | Close at every instruction between public entry and registration; close fails/cancels halfway through drain | Group already dead for automatic admission; no post-close **H**. |
| A8-02 | Child admitted after parent revocation, sibling group close, copied ContextVar on same thread, forked process or reused thread identifier | Exact scope/process/ancestor/group binding refuses. |
| A8-03 | Child process commits marker between durable validation and clock check | Impossible under writer reservation **B**; no **D** before release, or **D** wins and no **H**. |
| A8-04 | Bypass through `_purge_auto_reference_images_locked`, generic `add_artifact`, retention or 6b notice | Every SQL writer excluded by **B**; no local-lock/SQL inversion. |
| A8-05 | Insert second bundle/review artifact or cancel/change ETag of lineage parent during child handoff | Both commits excluded by same DB writer reservation; every predicate read from its view. |
| A8-06 | Use a pre-gate SQLite snapshot, cached purge state, old store instance or old running binary | Fresh snapshot/version/identity refusal; mixed-version deployment disallowed. |
| A8-07 | Replace DB or sidecars/use-lock while open; symlink/junction/hardlink aliases; different roots for one store | Detect/refuse unsupported aliases/identity changes; no split database authority. |
| A8-08 | Pass read-view connection to another thread/loop or fork; borrow nested transaction; reader closes borrowed connection | Exact view/process/thread/lifetime checks; owner alone closes; no inherited authority. |
| A8-09 | Hold **B**, then wait for **U**; hold **L** while SQL blocks; run validation that writes/reenters DB | Forbidden order and read-only-view enforcement; no SQL/network under **L**. |
| A8-10 | Reentrant test clock revokes group/lease during final check; wall clock rolls backward; expires at equality | Final local recheck refuses; exact comparison; rollback contract explicitly decided, never guessed. |
| A8-11 | Pause after **H** but before SDK entry, then revoke/expire | This may still invoke under the commit contract; acceptance must name this boundary. It breaks any claimed socket-time guarantee. |
| A8-12 | Return/reuse prepared wire or commit permit; mutate checked plan; retry after partial send with old permit | No public capability; one invocation owner; fresh gate per retry; partial-send ambiguity retained. |
| A8-13 | SDK stores lazy reader or returns while a child still reads plan | Eager byte leaves and accurate backing lifetime required; keep buffers/ownership or precise unsupported result. |
| A8-14 | Task completes before timer with copy callback delayed; exception/cancelled result; worker done on another thread | Backing-terminal result wins according to documented observer semantics; first interrupt preserved. |
| A8-15 | Proxy cancelled while backing suppresses cancellation or keeps running | Never reclaim slot/handed buffer or claim terminated from proxy state. |
| A8-16 | Crash before/after marker DB commit, during deletion, after **H** and before result | Correct pending/revoked/incomplete/ambiguous state; no reset or automatic resend. |
| A8-17 | Saturate automatic checks so purge or unrelated writes get busy; use nondefault busy budget | Honest not-committed result; ordinary budget honored; bounded admission, no false success/fairness claim. Measure unrelated-job throughput. |
| A8-18 | Explicit-only request after group close, off profile hash, normal explicit same-tick completion | Preserve baseline explicit behavior; no authority I/O for off/explicit plans; FIX-F3 regression closed. |
| A8-19 | Add ordinary encoder-export helper/alias, redirected transport, new executor seam | Existing reader/producer inventory negative controls reject; inventories supplement runtime proof. |
| A8-20 | Cleanup/unlock error hides CancelledError/KeyboardInterrupt/SystemExit or leaks payload in cause/log | Preserve first interrupt/type, sanitize retained diagnostics, retain uncertain ownership. |
| A8-21 | Qualify using 3.49.1 primitive success while concurrent WAL checkpoint behavior remains affected | Block runtime qualification pending approved fixed build; retain source/version evidence, no unsupported immunity claim. |

## Open questions for Fable and PM

1. **Boundary, release gate blocker:** confirm that **H** is ownership transfer to the internal invocation boundary, allowing the A8-11 history. If authority must instead hold at SDK entry/actual write/receipt, select a different architecture and state the provider enforcement assumptions; do not accept C5 under stronger wording.
2. **Mutation closure:** Fable should try to invalidate a non-SQL predicate while **B** is held, or find a validator opening a stale/side connection. The concrete lineage-parent dependency is why this recommendation chooses C5; selecting C1E instead requires a complete multi-job writer protocol, not just a purge mutex.
3. **Contention semantics:** accept nonblocking handoff reservation plus ordinary configured SQLite wait for purge/store writes? Current active-use conflict means marker already committed; pre-marker busy must be distinguishable. Benchmark full grant validation's reservation duration and unrelated-job impact before choosing an optimization. A new retry/fairness policy needs configuration/API review, not a hidden loop.
4. **Purge-complete meaning:** retain disk/artifact drain only, with already-handed buffers/remote copies outside recall? If completion must include all local detached transports, C2 ownership extension is needed. Neither variant recalls remote copies.
5. **Version rollout / storage:** approve stop-all-processes migration, local supported filesystems and a SQLite runtime with E21's fix; choose schema/protocol version enforcement. Is power-loss authority durability an acceptance requirement beyond process crash? Existing marker publication needs separate evidence for it.
6. **Clock residual:** retain the injected aware-clock semantics and ATK-PRO-05 residual, or approve a monotonic elapsed cap/clock-health contract? Never infer a fixed scheduling-resolution margin from the catalogue alone.
7. **FIX-F3 observer semantics:** accept backing-done at owner resumption, even if timer previously revoked a still-pending token, while preserving cancellation precedence? This matches the requested explicit-input compatibility direction; it is distinct from a new wall-clock completion cutoff.

## Commands, experiments and limits

Read-only `git status --short`, `git branch --show-current`, `git rev-parse HEAD`, scoped `rg -n` / `Get-Content` over named code/reviews/tests/configuration; official-documentation lookups only. Startup indexes, local/parent rules and lessons were consulted. Parent `tasks/PM_POLICY.md` was read from the canonical project after observing it is absent in this older worktree. Broad command output was sometimes truncated; substantive claims above use subsequent targeted reads. No .secrets directory/file was opened, searched, copied or hashed.

Probe command (PowerShell; no install):

```powershell
$env:PYTHONNOUSERSITE='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH=(Join-Path $PWD 'src')
$env:TEMP=(Join-Path $PWD '.tmp\a8-research')
$env:TMP=$env:TEMP
$env:CUDA_VISIBLE_DEVICES='-1'
& 'D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe' -s -B .tmp\a8-research\lock_probe.py
& 'D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe' -s -B -m pip --version
```

Both probes asserted canonical interpreter prefix, worktree `image_correction.__file__` and disabled user-site/bytecode; the OS-lock probe additionally asserted non-inheritable fd in parent and every child. Every child used `sys.executable`, `close_fds=True`, worktree cwd, captured output and a 30-second test watchdog; children exited and were joined. Pip **25.0.1**, canonical `.venv`; no package changed. Only the minimal package initializer was imported from the project, not GPU/model modules. The SQLite probe used the same command/environment with `sqlite_probe.py` substituted.

| Probe, one bounded run | Observed |
|---|---|
| CRT parent exclusive / child exclusive | Refused, errno 13 |
| LockFileEx parent exclusive / child shared | Refused, Win32 error 33 |
| LockFileEx parent shared / child shared | Acquired |
| LockFileEx parent shared / child exclusive | Refused, Win32 error 33 |
| Unlock after each matrix row | Subsequent exclusive child acquired |
| CRT child `os._exit(23)` while locked | Fresh child acquired after process exit |
| LockFileEx exclusive child `os._exit(23)` while locked | Fresh child acquired after process exit |
| Same-process second `os.open` under CRT lock | Refused, errno 13 |
| SQLite child updates parent row while parent owns read-only BEGIN IMMEDIATE reservation | SQLITE_BUSY; original row unchanged |
| SQLite child retries after parent's rollback | Commit succeeds; next fresh reservation sees revoked=1 |
| Read-only reservation lifecycle | Rollback changes no rows; no per-handoff receipt/write needed for exclusion |

All assertions passed. Reported lock-call durations rounded to `0.0` by this clock/run; **no latency bound or benchmark is inferred**. Abrupt `os._exit` is a process-exit probe, not hard power loss. No inherited-handle transmission, fork behavior, filesystem replacement, Linux execution, actual new protocol, property suite or runtime regressions were executed here. These remain **not_run**. Existing review probes were read, not rerun; no full suite, lint/mypy, mutants, GPU, SDK transport, provider, model or quality/performance acceptance was run. Documentation URLs were the only network activity.

Both probe sources are preserved below for reconstruction after deleting scratch. Cleanup and final diff checks are recorded after completion.

**Final checks / cleanup:** both probes exited successfully and all their children were joined. Verified the scratch directory and its direct children were ordinary non-reparse entries inside this worktree, then removed the four exact owned files and empty directory without recursive traversal. Reclaimed **18,769 logical file bytes** (filesystem allocation savings not measured); `.tmp/a8-research/` is absent. No probe report is left outside this document; both sources and outcomes are retained here. An initial combined cleanup command was policy-rejected without execution; explicit literal-path, nonrecursive cleanup subsequently succeeded. `git diff --no-index --check -- NUL tasks/R3_A3_A8_DESIGN_RESEARCH_ASTRA.md` passed; Markdown fences balanced and no trailing whitespace found. Self-review covered the three defect classes, candidate tradeoffs, transaction/lock ordering, explicit/off behavior, dependency evidence, configuration rows, claims versus not_run, and the final C5 recommendation's consistency. This is author self-review, not independent acceptance.

Git remains `r3-a3-20261007` at `0f52e0ca7148de39dee2e1eaa3441f03b7a3848d`; only this new task document is untracked. `git diff --quiet HEAD -- src tests configs` returns 0. No commit or push.

## Handoff

- **Current status:** research complete; design **REVIEWING / proposed**, runtime remains **FAIL**. C5 conditional recommendation; boundary, read-view closure, contention API, rollout and fixed SQLite runtime need PM synthesis.
- **What was already done:** traced all named failures and consumers, including a concrete cross-job authority dependency; compared six variants in five design families; verified primary primitive/callback/storage documentation and installed versions; ran bounded native Windows OS-lock and SQLite arbitration probes; specified allowlist, lock order, configuration audit, implementation scope, tests and attack list.
- **What the next agent must do:** Fable provides one advisory challenge, especially questions 1-3; PM synthesizes a concrete design; fresh Sol and Gemini review it; only then assign implementation with the task template and approved configuration impact. Run native Linux/Windows schedules before release acceptance.
- **What must not be repeated:** snapshot-only close; process-local ordering of durable revocation; unlocked epoch check; authority lock through SDK I/O; proxy-done as backing termination; delayed cancellation hooks; per-provider point fixes; false power-loss/fairness/receipt-time claims; dropping A3; another implementation attempt before design review.

## Appendix: disposable probe source

The following is the exact source used, retained as documentation rather than a tracked test or runtime module.

```python
"""Disposable offline Windows lock experiment; never imports SDKs or credentials."""
import ctypes
from ctypes import wintypes
import json
import msvcrt
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import image_correction
assert Path(image_correction.__file__).resolve() == ROOT / "src/image_correction/__init__.py"
assert sys.flags.no_user_site and sys.dont_write_bytecode
assert Path(sys.prefix).resolve() == ROOT.parents[2] / ".venv"
HERE = Path(__file__).resolve().parent
PATH = HERE / "authority.lock"
GUARD = 30  # Test-only child watchdog; not a lock deadline.

class Overlapped(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t),
                ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD),
                ("hEvent", wintypes.HANDLE)]

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.LockFileEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                             wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(Overlapped)]
kernel.LockFileEx.restype = wintypes.BOOL
kernel.UnlockFileEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                               wintypes.DWORD, ctypes.POINTER(Overlapped)]
kernel.UnlockFileEx.restype = wintypes.BOOL

def lock(fd, mode):
    if mode == "crt":
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True, 0
        except OSError as exc:
            return False, exc.errno
    overlap = Overlapped()
    ok = kernel.LockFileEx(msvcrt.get_osfhandle(fd), 1 | (2 if mode == "exclusive" else 0),
                           0, 1, 0, ctypes.byref(overlap))
    return bool(ok), 0 if ok else ctypes.get_last_error()

def unlock(fd, mode):
    if mode == "crt":
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        overlap = Overlapped()
        assert kernel.UnlockFileEx(msvcrt.get_osfhandle(fd), 0, 1, 0, ctypes.byref(overlap))

def open_lock():
    fd = os.open(PATH, os.O_CREAT | os.O_RDWR, 0o600)
    assert not os.get_inheritable(fd)
    return fd

if len(sys.argv) > 1:
    mode, action = sys.argv[1:]
    fd = open_lock()
    start = time.monotonic()
    ok, code = lock(fd, mode)
    print(json.dumps({"ok": ok, "code": code, "seconds": time.monotonic() - start}), flush=True)
    if action == "crash":
        assert ok
        os._exit(23)
    if ok:
        unlock(fd, mode)
    os.close(fd)
    raise SystemExit(0)

def child(mode, action="try"):
    run = subprocess.run([sys.executable, "-s", "-B", str(__file__), mode, action],
                         cwd=HERE, capture_output=True, text=True, timeout=GUARD,
                         close_fds=True)
    assert run.returncode == (23 if action == "crash" else 0), run.stderr
    return json.loads(run.stdout)

results = []
for holder, contender, expected in [("crt", "crt", False), ("exclusive", "shared", False),
                                     ("shared", "shared", True), ("shared", "exclusive", False)]:
    fd = open_lock()
    assert lock(fd, holder)[0]
    try:
        outcome = child(contender)
        assert outcome["ok"] is expected
        results.append({"holder": holder, "contender": contender, **outcome})
    finally:
        unlock(fd, holder)
        os.close(fd)
    assert child("exclusive")["ok"]

for mode in ("crt", "exclusive"):
    assert child(mode, "crash")["ok"]
    outcome = child(mode)
    assert outcome["ok"]
    results.append({"crashed_holder": mode, "reacquired": True})

fd = open_lock()
assert lock(fd, "crt")[0]
other = open_lock()
try:
    second = lock(other, "crt")
    assert not second[0]
    results.append({"same_process_second_open_refused": True, "errno": second[1]})
finally:
    os.close(other)
    unlock(fd, "crt")
    os.close(fd)

print(json.dumps({"python": sys.version, "executable": sys.executable,
                  "platform": platform.platform(), "results": results}, indent=2))

```

### SQLite arbitration probe


```python
"""Disposable two-process SQLite authority-arbitration primitive probe."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import image_correction
assert Path(image_correction.__file__).resolve() == ROOT / "src/image_correction/__init__.py"
assert sys.flags.no_user_site and sys.dont_write_bytecode
assert Path(sys.prefix).resolve() == ROOT.parents[2] / ".venv"
HERE = Path(__file__).resolve().parent
DB = HERE / "arbiter.sqlite3"

if len(sys.argv) > 1:
    connection = sqlite3.connect(DB, timeout=0, isolation_level=None)
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("UPDATE authority SET revoked=1 WHERE job='parent'")
        connection.execute("COMMIT")
        print("committed")
    except sqlite3.OperationalError as exc:
        assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
        print("busy")
    finally:
        connection.close()
    raise SystemExit(0)

def child():
    return subprocess.run([sys.executable, "-s", "-B", str(__file__), "write"],
                          cwd=HERE, close_fds=True, capture_output=True, text=True,
                          timeout=30, check=True).stdout.strip()

connection = sqlite3.connect(DB, timeout=0, isolation_level=None)
assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
connection.execute("CREATE TABLE authority(job TEXT PRIMARY KEY, revoked INTEGER)")
connection.execute("INSERT INTO authority VALUES ('parent',0),('child',0)")
connection.execute("BEGIN IMMEDIATE")
assert connection.execute("SELECT revoked FROM authority WHERE job='parent'").fetchone() == (0,)
assert child() == "busy"
assert connection.execute("SELECT revoked FROM authority WHERE job='parent'").fetchone() == (0,)
connection.execute("ROLLBACK")
assert child() == "committed"
connection.execute("BEGIN IMMEDIATE")
assert connection.execute("SELECT revoked FROM authority WHERE job='parent'").fetchone() == (1,)
connection.execute("ROLLBACK")
assert connection.total_changes == 2
connection.close()
print(json.dumps({"sqlite": sqlite3.sqlite_version, "child_writer_during_reservation": "busy",
                  "child_writer_after_release": "committed", "fresh_read": "revoked",
                  "reservation_wrote_no_rows": True}))

```
