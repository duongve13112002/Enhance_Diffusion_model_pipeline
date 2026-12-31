> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 8: independent Sol design review

**VERDICT: REVISE.** The B-bracket is a sound durable-writer arbiter for the inspected store, but the PM's shortened local allowlist loses two requirements from Astra's design: recheck after an injected clock callback, and refuse authority copied into another process. One P1 is reproduced with the proposed bracket and real authority/material; one P1 is reasoned through the full Linux fork path. No P0 or additional blocking P2 is claimed. These are design findings, not claims that attempt 8 has been implemented or tested.

Reviewer assignment: GPT-6.1 Sol, high effort, fresh reviewer. Date: 2026-10-08. Branch `r3-a3-20261007`; reviewed HEAD `c0e7599050a5a5f3b5d426300d08cd4f47d2f507`, after `f30d94d`. Initial tracked status was clean. `git diff --quiet 71feac4 -- src tests configs` returned 0: runtime/test/profile bytes remain the A7-fix candidate. Scope: the attempt-8 brief, Astra C5 and A8-01..21, Fable B-bracket advisory, A7-fix Sol reproductions, cited runtime and reachable validators/consumers. Only this report is a tracked deliverable. No runtime/test/profile changes, commit, push, environment installation, GPU/provider call or secret inspection.

## Findings

### R8-SOL-F1 — P1 — final injected clock can revoke after the local checks

**Label: reproduced, design-scaffold CPU probe.** Locations: `tasks/R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md:1729`, `:1737`; advisory `tasks/R3_A3_A8_ADVISORY_FABLE.md:44-47`; current `src/image_correction/auto_reference_access.py:183-191`, `:343-346`; `admitted_threads.py:28`, `:59-61`; registry clock `reviewed_authorizations.py:319`, `:337`, `:669-673`. Astra explicitly requires the missing post-clock recheck at `tasks/R3_A3_A8_DESIGN_RESEARCH_ASTRA.md:122`, `:138`, and attack A8-10 at `:284`.

**Class/root cause:** callback reentrancy inside an RLock critical section. Excluding other threads does not exclude a synchronous same-thread authority change. The brief says to keep the injected clock, sample it last with no work after it, then commit. The advisory's `_check_local` lists liveness followed by the clock but contains no post-callback recheck. An admission's public `revoke()` reenters the same RLock successfully; the clock returns a valid aware time after that revocation.

**Reproduction:** `.tmp/a8-design-review/probe.py` constructed genuine material with `prepared_at`, entered real dispatch and `OperationGroup.operation`, encoded the actual automatic bytes through `_Release`, acquired a real private SQLite `BEGIN IMMEDIATE` bracket, ran `require_current()`, then under L checked admission, scope, registered lease, grant's active lock and exact dispatch owner. The group remained OPEN. Only the final injected clock called `admission.revoke()` before returning the original valid clock result. The scaffold then performed the advisory's handoff and a labelled invocation, after rollback/close of B. No token/lease/material was forged and no runtime file was edited. Exact invocation bytes equalled the stored automatic blob.

Observed event order: **`C -> H -> invoke`**, `exact_automatic_bytes=true`. Expected: C committed before H, so refuse and make zero invocations. B was genuinely held throughout validation/commit; durable arbitration cannot fix this local race. This is not the allowed A8-11 history, which requires **H before revocation**. It also demonstrates why the brief cannot merely wrap the old `_check_release`.

**Minimal design revision:** restore Astra's rule: invoke the injected clock under L, then recheck every local conjunct after that callback and before H. Restrict all remaining work to fixed memory checks/assignment; no further callback, I/O, logging or lock acquisition. Clarify D6's "no work after it" to allow this mandatory recheck. Do not replace RLock with a non-reentrant lock and turn the attack into a hang. Pin A8-10 with admission revoke, ancestor/group closing and scope/lease invalidation variants; no token resurrection.

**Sibling sweep:** the probe exercised admission revoke; group/ancestor revoke and scope/lease removal are reasoned siblings because the same final callback can change their L-protected state after their last check. The shared gate reaches sync/async Images, sync/async Qwen, Gemini and visual/identity via Qwen, so provider-specific patches would leave the class open.

### R8-SOL-F2 — P1 — copied process-local membership remains usable after fork

**Label: reasoned, full code path; native Linux reproduction not_run.** Locations: brief `tasks/R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md:1735-1737`, `:1742`; missing original-process conjunct from Astra `tasks/R3_A3_A8_DESIGN_RESEARCH_ASTRA.md:118`, `:120`, `:158`, `:204`, A8-02 at `:276`. Current scope stores a thread ID but no process ID (`auto_reference_access.py:144-172`); group/admission store only memory state (`admitted_threads.py:47-57`, `:87-108`); issuer/minted membership are weak references and a WeakKeyDictionary (`correction_jobs.py:3320-3343`; `reviewed_authorizations.py:339-341`, `:707-719`). Registered leases and grant dispatch ownership are also memory state (`correction_jobs.py:1642-1648`, `:3362-3373`). None of these four modules checks PID or invalidates copied authority at fork.

**Class/root cause:** copied local authority is treated as authority minted in the executing process. A fresh *SQLite connection* confines B to the child thread, but does not prove that its scope/use/lease/admission originated there. B's freshness and process confinement cannot substitute for process binding of the other conjuncts. The condensed brief lists only membership/liveness/owner checks, all of which are copied together.

**Concrete Linux schedule:** use a single-threaded parent, with no B or L held at fork. During genuine dispatch under U and a group operation, prepare an encoded release; fork; child waits on a pipe. Parent commits group closing/local C under L, then acknowledges it. No durable purge D is required. The child continues with the inherited context, opens its own fresh B, calls `scope.use.require_current()`, takes its own L and checks the brief's list 3. Its copied admission and group are live/OPEN, scope active, lease in the copied store set, grant in the copied registry, active grant lock still locked and dispatch-owner ContextVar still matching. Registry validation sees unchanged valid durable evidence. The child can commit H and invoke with automatic bytes after the parent's completed C.

Path: inherited `_SCOPE` / `_ADMISSION` -> `_admitted` (live copied admission) -> `AutoReferenceUse._registry` (copied live issuer and exact membership) -> `_check_auto_reference_grant` (fresh valid SQL/files) -> local membership/owner/clock checks -> H -> `release_to_transport` or its async counterpart invocation (`auto_reference_access.py:355-370`). Adding the proposed group reference/state alone still copies OPEN at fork. Existing Linux U is `flock` (`gpu_lease.py:127-130`), whose inherited open-file description is not a fresh child authority grant; non-inheritable descriptors protect exec, not fork. This schedule requires no memory reflection, raw DB mutation, stale connection, provider call or old binary.

Expected: inherited dispatch/use/lease/admission can never authorize a child H, irrespective of whether parent subsequently closes. This was an explicit Astra allowlist requirement, not a newly imposed SDK-entry guarantee. The shorter brief/advisory omit its implementation obligation while still requiring A8-02 coverage.

**Minimal design revision:** bind local authority to an immutable originating-process identity and check it before any automatic read/H, including direct-dispatch-thread admission. A fork hook may invalidate copies, but must not unlock/release inherited U or otherwise disrupt the parent's ownership. A child must freshly resolve/mint its own authority rather than use inherited objects. Include this safety invariant in the local list/configuration audit; use an actual Linux fork/pipe test, with explicit Windows not-applicable status and normal spawned-process controls on both OSes.

**Sibling sweep:** copied admission, group, scope, minted-use membership, lease membership and dispatch owner all participate. The actual B connection is new and correctly thread-owned in this counterexample. Matching thread IDs and newly opened connections therefore do not close the class. Restart/scalar-reconstruction tests are different schedules and do not cover fork.

## Answers 1–3: class closure, D2 and lock order

### Class-level disposition

| Prior finding | Design disposition | Evidence / remaining requirement |
|---|---|---|
| FIX-F1: snapshot close admits later operations | **The five original schedules are closed by the proposed monotone group rule; full local-authority class is incomplete.** | Registration and `begin_close` share L; post-C registration is dead, independent of `_live` enumeration. Apply at Images `openai_images_editor.py:923-934`, `:1465-1475`, Qwen `qwen_client.py:602-605`, `:939-942`, visual `visual_composition.py:376-384`. Preserve explicit input behavior and parent/group chaining. R8-SOL-F1/F2 are remaining local invalidation schedules. |
| FIX-F2: another process commits purge between final read and H | **B-bracket closes this durable writer class, conditional on the inspected connection/file/identity contract.** | D commits first -> every fresh validator sees its marker; B wins -> no SQL writer can commit D before H/B rollback. All SQL writers, including parent mutations and second binding rows, share this database. Real two-process control below corroborates arbitration, not completed implementation. No cooperating-store schedule with a valid purge D committed before H and an invocation was found under these assumptions. |
| FIX-F3: completed backing work loses to delayed proxy copy | **D7 gives a sufficient semantic repair, if implemented as backing reconciliation rather than a Boolean-only patch.** | Timer and owner resumption both inspect `_task` / `_inner`; synchronously/idempotently publish terminal result/exception/cancel on owner loop before `result()` is used. Never revive admission; caller cancellation propagates; proxy cancellation does not prove backing exit. Current `admitted_threads.py:170-201`, `:235-249`, `:267-281` and Images `openai_images_editor.py:1024-1048` expose both seams. Astra specifies settlement at `:185-189`. |

**Revocation schedule answer:** the reproduced local C-before-H schedule above still invokes; the reasoned fork schedule does too. A8-11, H-before-D/C with delayed SDK entry, is allowed by D1 and is not a finding. No residual *durable purge marker* D-before-H bypass is claimed for a properly validated B-bracket.

### D2 stop-condition inventory

**Stop condition not met in the inspected current readers.** Store objects retain paths, immutable settings, identity and a commit high-water mark, not a live connection or read transaction. `_connection` creates `sqlite3.connect(..., isolation_level=None)` at `correction_jobs.py:2592-2596`, yields and validates, then closes at `:2608`. These are fresh side connections after B. Since B excludes commits, all of their durable snapshots agree on mutable authority. Connection/setup PRAGMAs (`busy_timeout`, `foreign_keys`) do not mutate durable authority. No validator DML was found. The normal automatic fixture executed 34 such reads under B, all closed, with SELECT/PRAGMA only; conditional placement/lineage branches were source-traced, not reported as dynamically covered.

| Invariant 2 durable predicate / reachable branch | Full path and evidence | Freshness / writes |
|---|---|---|
| Purge marker set and marker payload | `require_current` (`correction_jobs.py:3352-3355`) -> `_check_auto_reference_grant` (`reviewed_authorizations.py:728-732`) -> `require_auto_reference_current` (`:675-680`) -> `auto_reference_purge_state/_auto_reference_purge_reasons` (`correction_jobs.py:1680-1713`) -> `artifacts_for_job` / `read_artifact` | Every row read uses fresh `_connection`; marker files hash-checked. No authoritative marker cache or validator write. |
| Authorization index and payload | `_fresh_auto_reference_authorization` (`reviewed_authorizations.py:652-667`) -> `resolve` (`:416-427`) -> `get_authorization` (`correction_jobs.py:2357-2369`) -> `_load` (`reviewed_authorizations.py:944-992`) -> artifact/job reads | Index reread and payload decoded/hash-bound; grant's stored authorization is compared with freshly resolved authority (`:660-663`), not accepted as a durable cache. No write. |
| Review artifact set / content / bound request and source | `_load` -> `_validate_review_binding` (`reviewed_authorizations.py:1043-1121`) -> `_stored_review_binding` (`:1352-1491`) -> `_bind_stored_request` (`:1280-1349`) -> `_artifact_bytes` (`:1262-1278`); store `artifacts_for_job/read_artifact/get_job` | Exactly-one sets reread, all files rehashed; cached support/source is compared to freshly bound bytes. No read transaction borrowed from preparation. No write. |
| Automatic bundle set/content/expiry | `_check_auto_reference_grant` (`reviewed_authorizations.py:735-755`) -> `_artifact_bytes` -> parse, evidence/digest/subject comparison | Grant material and digest are immutable claims; current bundle/set are reread. Allocation is process-owned, not a replacement for current durable authority. No write. |
| Ledger lineage parent ETag/state/cancel | `_stored_review_binding` (`reviewed_authorizations.py:1459`) -> `_verify_stored_ledger_lineage` (`:1495-1680`), especially fresh `get_job` at `:1566-1575`; parent request/source/reference reads at `:1576-1588` | Fresh per-call parent row and files. No cached parent ETag or writes. Hoisted digest optimization must preserve the parent row check inside B and immutable file bindings. |
| Conditional placement state/cancel and publication/claim/decision | `_load`, `_stored_review_binding`, `_validate_support_evidence` -> `resolve_placement` (`reviewed_authorizations.py:461-550`) / `_placement_metadata_limit` (`:1682-1692`) -> store `placement_for_child`, `placement_claim`, `placement_decision`, `get_job`; `reviewed_placement.py:352-397`, `:498-591` | All store entry points use `_connection`; child/parent state/cancel, accepted publication and lineage are reread. No store write in these validators. |
| Conditional frozen support preview | `_validate_support_evidence` (`reviewed_authorizations.py:1134-1165`) -> `load_stored_preview` (`support_preview.py:66-78`), assembly/config/provenance checks | Stored preview reread/hash-bound; assembly validates in-memory evidence, not a store writer or retained SQL read view. |
| Store schema, instance, generation, commit token, path identity | `_connection` -> `_validate_open_database` (`correction_jobs.py:2610-2653`) -> `CommitHighWater` (`commit_identity.py:96-154`) | Cached floor is anti-rollback evidence compared against a fresh SQL statement; it cannot turn an old authority value into current authority. Its short lock is released around SQL and outside L in the new design. Startup requires WAL (`correction_jobs.py:2965-2967`). New B API must preserve identity/version checks and verify its actual WAL mode. |
| Both purge paths, deletion, completion and selectors | Public `purge_auto_reference_images` (`correction_jobs.py:1911-1928`) / locked helper (`:1930-2027`) -> reasons/artifact reads -> `add_artifact` -> `_write_transaction` (`:2922-2930`). Owner API `correction_jobs_api.py:1021-1031`; retention/rights selectors `auto_reference_artifacts.py:248-315` | Reads are per-call. **Writes are expected here**, outside the handoff validator: started/completed markers, generation/token commit. `_auto_reference_purge_marked(connection,...)` (`:2036-2044`) reads the current write transaction, not a pre-B snapshot. Do not run purge or store initialization as a validator under B: that would self-BUSY. |

The ordinary job state/cancel fields require precise scoping. The research inventory names **lineage-parent** state/cancel (`Astra:169`); placement validation also checks its child. For an ordinary non-placement job, `_load` checks actor/request binding, not cancel/state (`reviewed_authorizations.py:982-988`). The disposable control committed `request_cancel` (`correction_jobs.py:1204-1260`), observed `cancel_requested=true`, purge state `none`, and `require_current()` still accepted under B. This is an existing cancellation-request behavior, **not a purge D** and not a new blocking finding. Do not claim the shorter list 2 now checks ordinary-job cancellation. If PM intends to add that semantic, specify it and its base-compatibility tests first.

### Invariant 4 file predicates

| File-safety reason | Evidence and disposition |
|---|---|
| Immutable rows, mutable set read inside B | Artifact UPDATE/DELETE triggers `correction_jobs.py:3131-3137`; authorization triggers `:3147-3153`. B also excludes inserts of a second review/bundle artifact: immutability alone would not. |
| Hash/size and stable contained file checks | `_artifact_bytes` `reviewed_authorizations.py:1265-1277`; `read_artifact/_read_artifact_record` `correction_jobs.py:1480-1523`; `_read_stable_artifact` `:2844-2893` verifies root, descriptor/path identity, size, regular file and bounded read. Covers authorization, review, request/source/reference, bundle, lineage/proposal and preview payloads. |
| Authoritative payload deletion follows D under U | Public purge commits marker before `_auto_reference_lease` (`correction_jobs.py:1916-1928`); locked helper marks before `path.unlink` and completion (`:1960-2027`). The only production caller of the locked helper is that U-owning public path. Thus no B->U wait when the marker transaction has ended. |
| Maintenance unlink exceptions are non-exporting | `add_artifact` staging cleanup (`correction_jobs.py:1381-1383`) and owned newly-created/refused target cleanup (`:1390-1410`, helper `:2823-2842`) do not delete a successfully admitted authority file to revoke it. These are not blanket "all unlink uses U" cases; preserve this distinction in file-predicate tests. B excludes their registration/write decision. |
| Unreadable or malformed marker refuses | Marker JSON/subject/reason/media failures `correction_jobs.py:1698-1712`; file/open/integrity failures propagate from `read_artifact`; `_check_auto_reference_grant` maps store failures to revocation (`reviewed_authorizations.py:757-765`). Never infer `none` from a failed marker read. |

No mutable-file authority bypass was found within the documented cooperating-process/contained immutable-artifact trust model. Raw privileged storage mutation, unsupported filesystem aliasing and remote recall are not established by this review; inherited-process local authority is separately addressed by R8-SOL-F2.

### Lock-order inventory

- **Existing L -> SQL/B and I/O under L:** handoff `auto_reference_access.py:343 -> :189 -> require_current -> registry/store` performs SQL and filesystem reads under L today. Both started-marker calls `correction_jobs.py:1920-1926`, `:1960-1966` hold L around filesystem publication and a bounded writer transaction. The brief explicitly removes all three; this must be structural acceptance evidence, not just the new bracket wrapper. No additional L->B path was found in the cited modules. The injected clock is also an arbitrary callback under L: R8-SOL-F1 requires its bounded local contract.
- **B -> U:** current public purge ends `add_artifact`'s write transaction before acquiring U (`correction_jobs.py:1921-1928`); the locked helper already owns U when it writes markers/completion. No writer acquires U while retaining its SQL transaction in the inspected paths. New marker method must return only after commit/connection cleanup, then try U once.
- **Consumer mutex -> L:** Images revokes before `_close_lock`, `_sync_close_lock` and `_sync_condition` (`openai_images_editor.py:926-928`, `:1467-1474`); edit releases the condition before preflight/gate (`:1509-1517`). Visual state checks release `_lock` before group registration (`visual_composition.py:286-297`, `:350-355`), and close revokes before `_lock` (`:378-382`). Qwen close takes no consumer mutex before group revoke (`qwen_client.py:604-605`, `:941-942`). Evidence-store locks are not held across the gate. No mutex cycle established.
- **Capacity semaphore held across H:** Gemini holds `_semaphore` around its operation, including the gate (`gemini_editor.py:357 -> :398`). This is a concurrency admission permit, not a mutex used to mutate authority. No reverse L->semaphore acquisition was found. The literal "consumer lock -> L" wording should explicitly distinguish this existing permit; do not move the whole provider call out of its configured concurrency budget. This is P3 wording clarification, not a proven deadlock.
- **Other local synchronization:** the grant's nonblocking active lock is held through dispatch; U precedes final B; its end first invalidates scope and unregisters lease under L, then releases the active lock. CommitHighWater's mutex is used during durable reads outside L and does not enclose SQL or another authority acquisition (`commit_identity.py:108-154`). New final local checks must not call the SQL-bearing `_check_auto_reference_grant` or store door again while L is held.

## Answer 4: acceptance sufficiency and portability

The tests are implementable on both platforms using labelled consumers, native sqlite3/VFS, subprocess pipes/events and the existing canonical environment. They are **not sufficient merely by implementing the brief's two connection/SQL patches**. Restore the detailed Astra allowlist and behavioral assertions below. Except where noted, these are implementation acceptance requirements, not additional independently blocking defects.

| Required addition/precision | Why / concrete assertion |
|---|---|
| Post-clock C-before-H and originating-process tests | R8-SOL-F1/F2. A8-10 needs a reentrant callback, not another thread waiting on L. A8-02 needs a real Linux fork with inherited authority and parent C acknowledged before child H; Windows marks that case not applicable and runs spawned-peer controls. |
| Initialize both real stores **before** the B barrier | Store `_initialize` itself acquires a write transaction (`correction_jobs.py:3158`) and commits generation. Starting/constructing the child store inside B can yield BUSY at startup without ever exercising the purge or parent mutation being claimed. Test peer readiness first, then acquire B and request mutation. Never wait for a successful D while intentionally retaining B; acknowledge BUSY/not-committed, release, then request/observe successful D. |
| Connection freshness instrumentation from before preparation through H | Patching only connections opened *inside* B detects leaks, but not a pre-opened cached connection or a cached durable value that opens no connection. Track connection creation/SQL transaction/close lifetime and thread/store identity; include stale-read and cached-result negative controls for each durable predicate, including conditional placement/lineage/preview paths. |
| Actual `close`, not context-manager exit | sqlite3 connection context management commits/rolls back; it does not close. Patch `sqlite3.connect` with a forwarding wrapper or `factory=Connection` subclass that observes `close()` and preserves SQLite semantics. The native control used a subclass. Detect validator writes through SQL/authorizer instrumentation too: `_write_transaction` patch alone misses direct DML. |
| Observe full FIX-F3 result consumption and ownership | Assert `wait()` plus immediately usable `result()/exception()/cancelled()` under queued proxy-copy, not merely `wait()==True`. Include timer-pending -> backing terminal before owner resumes, task/future success/error/cancel, caller cancel precedence, cancellation-suppressing backing, late queued copy, retained Images slot and handed buffers. All asyncio proxy writes occur on owner loop; thread terminal observation is safe. |
| Writer/file negative controls and outcomes | Both marker paths, generic marker insert, malformed/unreadable marker, second bundle/review insert, parent ETag/state/cancel, retention/owner revoke and future 6b writer participation. Assert exact distinct outcomes: pre-D BUSY is not committed; post-D U conflict is revoked/drain-incomplete; completed means disk drain only. Assert no generation advance or new rows from read-only B rollback. |
| Schema/restart/cleanup failure controls | Quiescent 7->8 migration preserving rows/instance/token evidence; previous schema migrations retained or explicitly refused before DDL; old process per-open refusal; future/corrupt version refusal; crash releasing B; committed D survives restart; failed rollback/close suppresses invocation and does not create automatic retry; interrupt precedence and no leaked ownership. These are only broadly covered by "attack list as a tracked table" in the short brief. |
| State machine executes implementation histories | Pure model plus bounded real driver is correct. Encode B exclusion as an actual precondition; record causal D/C/H/invocation events, not cross-process timestamps. Pin old schedules and new findings; ensure mapping-table existence is not counted as behavioral coverage. Keep CI/explore settings effective and named 30-second-or-larger hang guards separate from product deadlines. |
| D8 / off / explicit controls | Measure full validator B occupancy and unrelated writes at nondefault ordinary busy budgets, including frozen preview and lineage recomputation, not only hash time. Retain all twelve off pins, ten off profiles, explicit `aeadc07` completion semantics, T3/T5 and frozen 6b interfaces. Hash-scope tests accompany changed implementation-file inventories. Profile comments must not be misreported as runtime setting changes or automatic evidence requalification. |

SQLite exclusion and the state-machine APIs have primary-source support; native platform acceptance is still required. [SQLite isolation](https://sqlite.org/isolation.html), [Python 3.12 sqlite3](https://docs.python.org/3.12/library/sqlite3.html), [Hypothesis stateful testing](https://hypothesis.readthedocs.io/en/latest/stateful.html). Avoid fake `sys.platform` qualification; Python `os.fork` is Unix-only and child authority must be refused where supported. [Python process APIs](https://docs.python.org/3.12/library/os.html#os.fork).

## Answers 5–6: configuration and PM decisions

**Review configuration impact: none.** Only this Markdown report and disposable synthetic probes changed. The design changes internal authority/lifecycle/protocol behavior; no model/provider/path/device/resource/inference setting is added. The implementation must still audit each row, including newly named internal literals. All proposed tests in the following audit are **planned/not_run**, except the specifically labelled probe evidence above.

| Operational value / behavior | Configuration path and validation | Profile / documentation | Override or failure acceptance | Literal class |
|---|---|---|---|---|
| Ordinary store BUSY budget | `correction.store.busy_timeout_ms`; strict integer (0,60000], `config.py:4426-4429`; store converts ms->seconds | Existing correction profiles | Nondefault ordinary write/purge budget remains honored while handoff admission does not inherit it | configurable, unchanged |
| Handoff reservation wait / transaction mode / lifetime | No setting: `timeout=0`, explicit `BEGIN IMMEDIATE`, `ROLLBACK`; private same-store/thread connection; no `_commit_write` | Planned comments in `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/correction.example.yaml` | BUSY zero invocation, no gate retry/sleep; actual busy_timeout remains zero; rollback no generation change; exception/cleanup tests | zero wait safety-bound; SQL transaction names protocol-bound |
| Lease TTL | `correction.references.use_lease_ttl_seconds`; finite bounded float > margin, `config.py:4753-4769` | Existing auto-reference blocks | Nondefault TTL; no extra margin subtraction or silent extension | configurable, unchanged |
| Expiry safety margin and clock | `correction.references.expiry_safety_margin_seconds`; finite >=0, `config.py:4752`; aware injected clock | Existing blocks; D6 residual documented | Nondefault/equality/crossed-expiry; post-clock revoke; no hidden Windows floor or new monotonic policy | margin configurable; final strict comparison/local recheck safety-bound |
| Consumer group and grant/admission/dispatch state | No user override; OPEN->CLOSING irreversible; complete ancestors/group/owner/lease checks under L | Design/handoff, all close paths | Late/failed/repeated/concurrent close, parent revoke; explicit-only baseline preserved | safety-bound, including state names |
| **Originating-process identity** | No user setting; reject inherited authority before read/H | Missing from short brief; restore Astra original-process invariant | Linux fork plus spawned-peer controls; never unlock parent's inherited U | safety-bound; required R8-SOL-F2 addition |
| Backing terminal reconciliation / drain | No setting; owner-loop idempotent settlement, backing ownership until terminal | D7 plus Astra `:185-189` | Task/future terminal-copy lag, exception/cancel, pending->done before owner resumption, slot/buffer retention | safety-bound |
| Store schema migration and refusals | Internal schema 8; no application 0.5/0.6 or ledger version reinterpretation | D5; store constants and both pre-DDL/initialize gates | 7->8 quiescent migration, old running binary, unknown future version, corrupt token, retained legacy policy | schema/refusal identifiers protocol-bound; migration quiescence safety-bound |
| Refusal codes / accounting | Fixed `handoff_busy`, precommit not-committed and revoked/drain-incomplete; sanitized | D3, API/outcome docs and handoff | Distinct API/record/metric assertions; no transport invocation or success claim on admission BUSY | protocol-bound; no hidden retry default |
| SQLite runtime compatibility | PM-approved dependency/runtime; actual `sqlite3.sqlite_version` recorded, no package change in review | `docs/dependencies-and-environments.md`, N061 | Fixed runtime source/build evidence on both OSes before release qualification; current 3.49.1 probe is not qualification | safety-bound release gate; version identity artifact-bound |
| Model family/variant/task/format; provider/endpoint/artifact identity | Existing schemas and profiles unchanged | Existing service/editor profiles | Existing controls retained; new model/service qualification not_run and outside design scope | configurable/artifact-bound, unchanged |
| Device/dtype/RAM/VRAM; workers/concurrency/batches | Existing schemas and resource profiles unchanged; internal B serializes checks, not transport | Existing profiles; D8 reservation occupancy report | Transport overlap, unchanged Gemini semaphore budget and explicit-job write impact; no inferred performance | configurable, unchanged |
| Geometry/steps/guidance/strength/seed; transport retry/deadline | Existing editor/runtime settings unchanged | Existing editor profiles | Fresh H per application retry, exact explicit behavior; SDK retry policy unchanged | configurable, unchanged |
| Retention lifecycle / directories / existing U primitive | Existing contained store/artifact roots, sweep interval and platform lock adapter | Existing profiles and storage docs | Mode-off retained data drains; contained path/replaced identity tests; U acquired once nonblocking, no lock stealing | paths/cadence configurable; existing lock basename/range protocol-bound; ownership safety-bound |
| Probe paths, synthetic material, child watchdog | `.tmp/a8-design-review/`; 30-second watchdog only | Disposable review evidence | Canonical interpreter/import-origin checks; all children joined; cleanup receipt below | test-only |

**Schema detail the brief should spell out (P3, reasoned):** changing `_SCHEMA_VERSION=7` to 8 alone is not a 7->8 migration. Current supported versions are 4/5/6/7 (`correction_jobs.py:442-447`, `:2943-2957`); `_initialize` also branches separately at `:3186-3252` and verifies current commit tokens. Preserve/introduce explicit version-7 migration handling in both gates, prove old running binaries fail at their next open, and preserve instance ID and token history. Do not reset durable authority or silently rebuild a store. This is an implementation requirement, not a claimed already-implemented migration defect.

| PM decision | Design review |
|---|---|
| D1 H boundary | Safe as the explicitly stated commit contract. No claim of authority at SDK entry, socket write or remote receipt. Already-handed one invocation is allowed; a retry needs new H. Does not authorize a cloud fallback or reference loss. |
| D2 B-bracket | Supported by current reader inventory and native probe. No stale/long-lived read or validator write requiring Astra's read-view fallback was found. Preserve identity/WAL/version checks on the new private reservation connection. |
| D3 contention | Fail-closed and implementable; distinguish whether D committed, retain ordinary configured store budget and bounded outer retry behavior. Never treat a local BUSY refusal as provider success or new provider-call permission. |
| D4 purge completion | Safe for the stated disk/artifact drain meaning; handed/local immutable byte copies and remote copies are outside recall. Do not claim secure erasure or absence of in-flight SDK work. |
| D5 rollout/SQLite | Quiescent migration is appropriate. N061 now reports runtime verification blocked and no fixed runtime qualified (`docs/note/N061-sqlite-wal-reset-runtime.md:38-56`, `:73-77`); do not describe a wheel/build as selected. A fixed WAL runtime remains release qualification, not a reason to reject the abstract B design or silently switch journal mode. [SQLite WAL-reset guidance](https://sqlite.org/wal.html#walreset). |
| **D6 clock** | **Unsafe as shortened: R8-SOL-F1.** Restore post-injected-clock local recheck. The separately accepted wall-clock rollback/scheduling residual is not used to demand a new margin or monotonic setting. |
| D7 backing-terminal wins | Safe with actual terminal reconciliation, first caller interrupt precedence and no admission resurrection; proxy-only done checks are insufficient. |
| D8 lineage work under B | Correctly calls for measurement and a conditional immutable-digest optimization. Whole validation also parses/recomputes lineage and may assemble preview support; report total B occupancy. Do not weaken parent row/evidence checks or widen configured busy/retry budgets as a workaround. |

No D1-D8 requests model substitution, dropped mandatory references, expanded edit masks, altered strict backend limits or cloud fallback, so none inherently contradicts `CLAUDE.md:180-188`, `:197-205`. D6's actual C-before-H release and the omitted process binding would nevertheless admit revoked automatic material; they must be fixed rather than accepted under valid schema or renamed as already-handed copies. Only the two proven P1 findings determine REVISE.

## Research evidence and coverage

| Question | Source/version, raw or summary | Finding / evidence class |
|---|---|---|
| Existing failures / intended semantics | Named brief, Astra/Fable notes and A7-fix review at reviewed HEAD; raw targeted source/reproduction reads | Historical FIX-F1/F2/F3 evidence reused as attribution, not claimed rerun; new review checked current matching runtime. source-verified |
| SQLite fresh side readers under B | CPython 3.12 sqlite3 docs; [SQLite isolation](https://sqlite.org/isolation.html); local Python 3.12.10 / SQLite 3.49.1; raw docs and real per-call store instrumentation | Fresh readers coexist with reservation; cooperating writer cannot commit; all 34 fixture validator connections closed. documented + experiment |
| Local reentrancy | Actual Python RLock/admission implementation and full proposed bracket scaffold with genuine authority | C committed in injected clock before H, exact automatic bytes invoked. experiment |
| Fork authority | Python 3.12 process APIs; Astra original-process allowlist; current scope/registry/lease/admission source and Linux flock adapter | Fork copies local authority state; a newly opened B does not fence it. reasoned; native Linux test not_run |
| Backing/proxy completion | `admitted_threads.py`, Images consumer, Astra `:185-189`; [Python Future callbacks](https://docs.python.org/3.12/library/asyncio-future.html#asyncio.Future.add_done_callback) | Reconcile terminal backing into proxy on owner loop; queued copy is not backing liveness. source-verified + documented; A8 behavior not_run |
| Stateful testing | Installed Hypothesis 6.168.3, primary stateful docs 6.168.5 and Astra state-machine plan | Bounded implementation driver plus pinned histories is feasible; model-only/table-only coverage is insufficient. documented + source-verified; new state machine not_run |
| WAL runtime qualification | N061 at `c0e7599`, official WAL-reset guidance; measured runtime 3.49.1 | Local primitive checks cannot qualify the affected build; no fixed deployment runtime is currently verified. documented + experiment/version inspection |

| Review dimension | Coverage / result |
|---|---|
| All three old classes | FIX-F1 monotone closing assessed; FIX-F2 durable ordering assessed/control passed; FIX-F3 semantic reconciliation assessed. Local completeness fails the two new design findings. |
| Every list-2 durable and list-4 file predicate | Row-by-row inventory above, including conditional placement/lineage/preview. No D2 stop condition found; ordinary cancel scope explicitly qualified. |
| All four consumer modules / five shared gate sites | Images sync/async, Qwen sync/async, Gemini, visual and identity convergence inspected; no provider wire changes proposed. |
| Lock order, blocking and I/O | Current three L->store paths identified for removal; no extra mutex cycle; Gemini semaphore wording note; callback under L remains a blocker. |
| Lifetime, cancellation and exceptional exits | Close monotonicity, T3/T5, backing ownership/proxy lag, caller interrupts, rollback/close failure acceptance reviewed. No live-lifecycle qualification claimed. |
| Security/secrets/evidence | Genuine test authority/material, no reflection forgery in clock probe; process-copy gap source-proven; no `.secrets` access; immutable metadata and hash checks retained. |
| Configuration/protocol/rollout | Explicit audit above; zero-wait safety policy, unchanged settings, process identity, schema migration/codes and pending SQLite release gate distinguished. |
| Acceptance / platform / property / mutation | Windows CPU probes; cross-process readiness/barriers; feasible Windows/Linux tests and missing negative controls specified. A8 suite/property/mutants not_run. |
| Documentation / constraints / PM decisions | Brief/research disagreements identified; D1-D8 assessed against section-10 boundaries; report only, no central document changes or publication. |
| Quality / performance / live inference | not_run, outside review; D8 measurement remains required. No transport/provider, visual quality or throughput claim from lock success. |

## Commands, observations and limits

Read-only Git status/branch/HEAD/delta; scoped `rg -n`, numbered `Get-Content` and primary documentation reads. Startup indexes, actual local/parent rules and lessons consulted; no independent reviewer's new report was used. Temporary harness imports existing labelled fixture helpers; source and child import origins checked. Canonical interpreter prefix, no-user-site and no-bytecode flags asserted. CPU-only: `CUDA_VISIBLE_DEVICES=-1`; no GPU/model execution. Pip metadata 25.0.1; no installs.

Executed from this worktree, with local `TEMP`, `TMP`, `HF_HOME`, `TORCH_HOME` and worktree `PYTHONPATH`:

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location) 'src')
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:TEMP = (Join-Path (Get-Location) '.tmp/a8-design-review')
$env:TMP = $env:TEMP
$env:HF_HOME = $env:TEMP
$env:TORCH_HOME = $env:TEMP
& 'D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe' -s -B .tmp/a8-design-review/probe.py
git diff --quiet 71feac4 -- src tests configs
```

Final successful probe output:

```text
FRESH_READER_CONTROL {"connections": 34, "all_closed": true, "sql": ["PRAGMA", "SELECT"]}
CLOCK_REENTRY {"events": ["C", "H", "invoke"], "exact_automatic_bytes": true}
REGULAR_JOB_CANCEL {"cancel_requested": true, "require_current": "accepts", "marker": "none"}
TWO_PROCESS_CONTROL {"during_B": {"outcome": "OperationalError", "marker": "none"}, "after_B": {"outcome": "committed", "marker": "completed"}, "next_bracket_refused": true}
ENV Python=3.12.10 SQLite=3.49.1 pip=25.0.1 Hypothesis=6.168.3 platform=win32
```

The writer child constructed the **real store before B**, announced READY, then received a purge command. It used normal configured 500 ms store waiting and reported its failure/marker state. After B release, another acknowledged command committed the real purge and the next reserved validator refused. Both processes used the canonical interpreter and worktree source. The child exited 0; its pipe-reader thread was joined and handles closed. This is a current-store primitive/design control, not an A8 consumer D/H acceptance test or fixed-SQLite qualification.

Two discarded harness setup runs: fixture import initially lacked the test-helper search path; after one successful run, a rerun reused a fixture directory and created ambiguous generated bundle rows. Neither is production evidence. The final harness adds `tests/unit` explicitly and owns a fresh UUID data root per run. No runtime/test fix was made for either setup issue.

**not_run:** Linux fork/native Linux suite, A8 runtime implementation, all proposed acceptance/property/mutation tests, full suite, lint/mypy/runtime static checks, fixed-SQLite platform qualification, crash/power-loss experiments, GPU/provider/model/network transport, quality or performance acceptance. Existing tests/reproductions were inspected rather than broadly replayed. Probe documentation URLs were the only network use.

### Reproduction core retained after scratch deletion

The disposable bracket used a private `sqlite3.connect(store._database_path, timeout=0, isolation_level=None)`, asserted WAL, executed `BEGIN IMMEDIATE`, and always `ROLLBACK`/closed on exit. It did not call `_commit_write`. The clock counterexample's full local decision core was:

```python
stored, _, prepared = prepared_at(fresh_owned_root)
marks = []
group = admitted.OperationGroup()

def consumer():
    with group.operation() as admission:
        release = access._Release({
            "image": access.ReferenceWireValue(first_image(prepared), "bytes")
        })
        scope = release._scope
        original_now = stored.registry.auto_reference_now

        def last_clock():
            admission.revoke()
            marks.append("C")
            return original_now()

        try:
            with bracket(stored.store):
                scope.use.require_current()
                with admitted.AUTHORITY_LOCK:
                    grant = stored.registry._auto_reference_grant(scope.use)
                    assert access._admitted(scope) and scope.active
                    assert scope.lease in stored.store._auto_reference_leases
                    assert grant.active.locked()
                    assert grant.dispatch_owner == [jobs._AUTO_REFERENCE_DISPATCH.get()]
                    # Group remains OPEN throughout this schedule.
                    stored.registry.auto_reference_now = last_clock
                    assert stored.registry.auto_reference_now() < scope.lease.deadline
                    release.handed = True
                    marks.append("H")
                    wire = release._resolved
            marks.append("invoke")
            assert wire["image"] == stored.built.blobs[first_image(prepared).blob.sha256]
        finally:
            stored.registry.auto_reference_now = original_now
            release.clear()

prepared.use.dispatch(consumer)
assert marks == ["C", "H", "invoke"]
```

This is intentionally the **proposed design's** local sequence on real runtime objects, not a patched tracked implementation. The contradiction is resolved only by restoring the omitted post-clock check.

## Handoff

- **Current status:** design review complete, **REVISE** for R8-SOL-F1/F2. B-bracket fresh-reader premise supported; D2 fallback not triggered. Current A7 runtime remains unaccepted.
- **What was already done:** inspected the full named design/reproduction/code paths, all durable/file predicates and consumer lock seams; reproduced post-clock local revoke under real B and exact material; ran fresh-reader, ordinary-cancel and real two-process purge controls; specified missing acceptance/configuration/rollout evidence. Scratch cleanup and final Git receipt follow below.
- **What the next agent must do:** PM triages the two P1 findings with the independent Gemini review, restores post-clock local recheck and original-process refusal in the authoritative brief, makes the acceptance precisions concrete, then commissions implementation. Preserve D1/D3/D4/D5/D7/D8 semantics; qualify the actual fixed SQLite runtime before release.
- **What must not be repeated:** code changes during design review; treating B as protection from a reentrant local mutator or inherited local authority; relabelling C-before-H as A8-11; starting the writer store inside B and counting initialization BUSY as writer coverage; model/table-only proof; broad old-suite/mutant replay; secret access; unapproved settings/dependencies; commit/push or claiming live/platform acceptance from these probes.

**Cleanup receipt:** removed only `.tmp/a8-design-review/`, **1,290,457 logical bytes**, 72 files and 30 directories, including probe scripts, synthetic stores and the cleanup helper. Verified resolved containment and every entry's ordinary/non-reparse identity before individual file unlink and reverse-order empty-directory removal; no recursive link traversal. Root is absent. The initial combined PowerShell cleanup command was rejected before execution by automatic policy; the subsequent narrowly scoped canonical-Python non-following cleanup succeeded. All other scratch, worktrees, model/environment/evidence and credential locations were preserved. No review child/thread remains.

**Final Git/check receipt:** `git diff --no-index --check -- NUL tasks/R3_A3_A8_DESIGN_REVIEW_SOL.md` emits no whitespace diagnostics (exit 1 for the new-file/no-index difference); `git diff --check` exits 0. Markdown has six balanced fences. `git diff --quiet 71feac4 -- src tests configs` remains 0. During final verification HEAD advanced to `a5b13eebb7896d2b1e4c95175027ea9b8e9341fe`, adding only `tasks/R3_A3_A8_DESIGN_REVIEW_GEMINI.md`; that report's contents were not read. `git diff --quiet c0e7599 -- src tests configs` also exits 0, so the reviewed runtime remains unchanged. Branch is `r3-a3-20261007`; the only status entry is this new untracked report. This reviewer made no commit or push.
