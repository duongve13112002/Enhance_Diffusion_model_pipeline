> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 8: Fable advisory (2026-10-08)

Claude Fable 5.1, `fable-advisor-high`, one consultation under decision 170c on `tasks/R3_A3_A8_DESIGN_RESEARCH_ASTRA.md` open questions. Advisory, not a user decision; the PM synthesis is the "Attempt 8 design brief" in `tasks/R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md`. Recorded verbatim from the agent's reply.

## Recommendation

C5's core (one SQLite `BEGIN IMMEDIATE` reservation as the process-shared arbiter for the handoff check, held through H, released before transport) is correct and is the smallest primitive that also covers the parent-job dependency. But Astra's implementation plan (read-view plumbing through every validator, 470-910 LOC) is larger than the guarantee needs. A "B-bracket" variant (section 4) gives the same guarantee with ~a fifth of the change surface, because of a property of the existing store I verified by code inspection: every store read opens and closes its own connection (`correction_jobs.py:2579-2608`), and the store refuses to run outside WAL (`:2965-2967`). Under WAL, a reader opened *after* B is acquired cannot observe a commit newer than B's snapshot, since B excludes every committer. So "stale side connection" is only possible for a read transaction that started *before* B, and no such long-lived connection exists in the store today.

## Q1. Boundary

"Authority holds at the handoff commit to the internal invocation boundary; bytes already handed over are not recalled" is a defensible product guarantee. Judgment: it is the strongest statement any local design can make, because no local mechanism can bind a remote provider's receipt to local revocation (Astra's E2/E14; lock-through-transport was already withdrawn). State it as a linearizability contract, not as a timing claim:

> Every automatic transport invocation has exactly one commit point H. At H, under one process-shared writer reservation and the local authority lock, all of the following were observed true: operation admission live and its group OPEN, dispatch scope active, lease registered, use grant registered, durable purge state `none` for the job and lineage valid for its parent, `now < deadline`. Any revocation (local C or durable D) whose commit precedes H refuses that handoff. A revocation after H addresses one invocation already owned by the transport; it produces no further handoff (each retry needs a new H), the result is rejected by the dispatch return check, and no bytes are recalled.

For reviewers: tests record D, C, H and invocation entry as events with barriers (never wall-clock inference) and assert allowed histories: `D<H` or `C<H` implies zero invocations; `H<D` implies at most one invocation and zero later handoffs. A8-11 (pause between H and SDK entry, then revoke) is an *explicitly allowed* history and must be listed as such in the brief so it cannot be filed as a finding.

## Q2. Attacks on C5

Code inspection, current HEAD of the worktree:

1. **Non-SQL mutable predicates exist and are process-local, not durable.** The grant table `_auto_reference_uses` (`reviewed_authorizations.py:339, 707, 717`), `grant.active`/`dispatch_owner` (`correction_jobs.py:1600-1601`), the lease set (`:1642-1648`), `scope.active` and admission state. Today they are checked under L only *through* `require_current()` (`auto_reference_access.py:189`). If the brief moves SQL out of L (as Astra requires) without an explicit local recheck list, the grant-registration check silently leaves L. The brief must name the local conjuncts rechecked under L.
2. **File-backed predicates.** Validators read artifact bytes from disk (`reviewed_authorizations.py:1262-1278`, `:1545`, `:1576-1580`; marker payloads at `correction_jobs.py:1695-1712`). These are safe under C5 only because rows are immutable (triggers `:3132-3136`), bytes are hash-checked, deletion happens after D under U, and an unreadable marker fails closed (`:1709-1712`). No gap found, but these are the reasons; the brief should list them as the "file predicate" allowlist so a future unlink path outside U is caught.
3. **Lock-order inversion present today.** L is held around `add_artifact` (`correction_jobs.py:1920-1926`, `:1960-1966`), i.e. L -> B(write, 5 s busy wait). With a handoff holding B then taking L, this is a 5 s stall under B, not a deadlock, but it breaks "L is a leaf lock". Must be removed (Astra agrees). I found no other process-local lock held across a write that validators take: `_register_lock` is used only in `register` (`reviewed_authorizations.py:355`), and `resolve` (`:416-427`) does not take it.
4. **Self-BUSY.** Any write by a validator inside the bracket waits `busy_timeout_ms` against the thread's own B, then fails. I found none on the resolve path (`add_artifact` at `:388` is registration only). Add a dynamic test that patches `_write_transaction` to raise inside the bracket.
5. **Latency under B.** Lineage validation hashes the parent's REQUEST and SOURCE_IMAGE bytes (`reviewed_authorizations.py:1576-1588`) on every final check. Under C5 that runs while holding the database-wide write lock. Explicit-only jobs' ordinary writes then wait or fail BUSY more often. Measure; if too slow, hoist immutable digest work before B and keep only the parent row check (`:1566-1575`) inside.
6. **Crash/restart.** SQLite releases the reservation on process death on both OSes; D committed before a crash persists and refuses on reopen. No gap. The schema check already runs per connection (`:2645-2652`), so a version bump ejects old processes at their next open, but not one already between its L-only check and transport: quiescent migration is still required.
7. **Windows vs Linux.** SQLite owns the VFS locks; project code opens the DB path only via `sqlite3.connect` and `lstat` (`:2582, :2618`), so the POSIX close-drops-locks pitfall does not apply. Identity uses `(st_dev, st_ino)` (`:2627`), valid on both.
8. **Starvation.** Nonblocking handoff admission means a burst of ordinary writes can make automatic handoffs refuse repeatedly. Fail-closed, but availability suffers; the refusal must be a distinct result (`handoff_busy`), counted, not retried in the gate.

## Q3-Q7

- **Q3 contention:** accept nonblocking B for handoff, configured wait for purge/store writes. Pre-marker BUSY must return "not committed", distinct from post-D "revoked, drain incomplete". No retry loop; the consumer's existing bounded retry with a fresh H is the only retry.
- **Q4 purge-complete:** keep the disk/artifact-drain meaning; do not adopt C2. Note the consequence explicitly: scope exit releases U while a handed transport may be in flight (Sol's coverage table), so "completed" never means "no local copy". Document, do not redesign.
- **Q5 rollout/storage:** schema version bump plus stop-all-processes migration; per-connection check already exists. Power-loss durability is not an A8 acceptance criterion (record as residual; marker row plus file are separate writes, E12). SQLite 3.49.1: make a fixed build a *release-qualification* gate, not a design blocker; B adds no WAL frames (read-only, rollback), so it does not worsen E21. I rely on Astra's E21 reading here, not my own.
- **Q6 clock:** retain the injected aware clock and ATK-PRO-05 residual; one sample under L, no work after it. A monotonic cap is a separate task.
- **Q7 FIX-F3:** accept backing-terminal-wins at owner resumption, token stays revoked, never revived; caller cancellation still propagates. Apply the same to thread-backed work: `expire()` must consult `_inner.done()`, not only `_result` (`admitted_threads.py:184-191, 235-245`).

## Simpler design (judgment)

```
hand_off():
    with store.handoff_reservation():        # private connection, timeout=0, BEGIN IMMEDIATE; ROLLBACK on exit
        scope.use.require_current()          # existing validators, fresh side connections are current under B
        with AUTHORITY_LOCK:                 # leaf lock: no SQL, no I/O
            _check_local(scope)              # admission+group OPEN, scope.active, lease, grant registered, dispatch owner, clock
            self.handed = True
            return self._resolved
```

Plus: drop L around both marker `add_artifact` calls; `OperationGroup` gains monotone OPEN->CLOSING state with `begin_close()` under L and registration refusing/dead after it; FIX-F3 backing-terminal check. Roughly 100-180 runtime LOC. What it gives up versus Astra's read view is proof-by-construction of freshness; replace it with two tests: (a) every connection opened inside the bracket is closed before the bracket ends (patch `sqlite3.connect`); (b) a real second process committing a marker during the bracket gets BUSY, and after release the next bracket refuses.

## Invariants for the attempt-8 brief (allowlist)

1. A handoff commits only inside one B held by this thread and one L nested inside it; B is released before any transport call; L is a leaf (nothing acquired under it).
2. Every durable predicate is read on a connection opened after B began and closed before B ends; no validator writes.
3. Local predicates (admission live, group OPEN, scope active, lease registered, grant registered with this dispatch owner, `now < deadline`) are rechecked under L after the durable reads.
4. A group moves OPEN->CLOSING once, under L; registration after CLOSING is dead for automatic use; close never reopens.
5. Terminal classification reads the backing object (task or concurrent future), never only the proxy; a revoked token is never revived.
6. Purge: marker commit uses ordinary SQLite writer exclusion with no process-local lock; U is tried once, non-blocking; "completed" only after drain.

Acceptance tests: the five Sol F1 registration schedules; the two-process D/H race in both orders with barriers; A8-11 as an allowed history; self-BUSY detection; parent-job ETag/cancel change during a child handoff; `expire()` with task-done and future-done copy lag; `aeadc07` explicit-input base comparison; lock-order probe (revoke from another thread while B holder is paused in store I/O).

## What would change my answer

If the PM wants authority at SDK entry or socket write, no local design qualifies and C4 with an egress owner is the only honest path. If a long-lived read connection is introduced anywhere, the B-bracket simplification is invalid and Astra's read view becomes necessary. If measured B hold time makes explicit-only writes fail at the configured budget, split the lineage digest work out of B before touching the busy policy.
