# N050: Linux managed-editor ownership (D5 Attempt 7)

## Purpose and evidence boundary

Close the source-level Linux HTTP refusal with process ownership that accounts for
session escape and double forks. Used by `editor_process.py`,
`flux2_private_http.py` and `qwen21_qualification.py`. This is an implementation
candidate, pending independent review and Linux CPU CI. Linux real-process and
GPU-live evidence are **not_run** locally under decision 105. No internet,
installation, cgroup write, model/provider call or GPU operation was performed.

## Selected mechanism

Each owned tree has its own single-threaded Python supervisor. It calls and
verifies Linux `PR_SET_CHILD_SUBREAPER` / `PR_GET_CHILD_SUBREAPER` before spawning
work. It has no other children. Orphans reparent to this supervisor, including
children that created new sessions or double forked. It signals only its direct
unreaped children, then repeatedly adopts and reaps further descendants. No other
thread reaps these children, so their PIDs cannot be reused between enumeration
and signalling. Success requires kernel `waitpid(-1, WNOHANG)` to raise `ECHILD`,
the original worker's exit status, a terminal control proof and supervisor exit.
Snapshots enumerate this owned subtree through each thread's procfs `children`
interface; they are resource telemetry, not the teardown proof.

A private AF_UNIX `SOCK_SEQPACKET` socket preserves command boundaries and detects
caller death. The supervisor endpoint is non-inheritable and workers use
`close_fds=True` with no passed control descriptor. On EOF the supervisor survives
the caller and performs the initial bounded cleanup, then retains ownership
until ECHILD even if the configured window expires. It handles TERM/INT by entering
cleanup instead of dying before reaping. Existing worker PDEATHSIG checks bind
the immediate supervisor PID. Nested compute supervisors are therefore also
owned by the HTTP supervisor, and its final `ECHILD` requires their entire trees
to disappear.

`PR_SET_CHILD_SUBREAPER` is per-process; this implementation neither changes a
system security policy nor sets the long-lived API/qualifier itself as a
subreaper. Missing prctl support/permission, unreadable procfs children, unavailable
seqpacket sockets, malformed/absent control proof or a cleanup deadline failure
refuses. There is no process-group or ancestry-polling fallback on the changed
launch/teardown paths. A forcibly killed guardian cannot report proof and fails
qualification; this is ownership of trusted managed workers, not a hostile-code
sandbox or protection from an external actor killing the guardian.

## Alternatives considered

- Parent-death signals alone do not cover arbitrary grandchildren: the setting
  is not a descendant-tree kill boundary. The existing PID/starttime tracker can
  miss a fork/reparent between observations.
- Setting the API parent as a subreaper entangles unrelated concurrent trees and
  leaves no living cleanup owner when that API process dies. A dedicated guardian
  avoids both problems.
- A cgroup v2 leaf and `cgroup.kill` provide kernel tree killing, but need host
  delegation, write outside project artifact storage and an additional reaping
  strategy. D5 does not need that deployment prerequisite with this guardian.
- pidfds are useful for non-child signal races. Direct unreaped children cannot
  recycle PIDs under this sole reaper, so pidfds are unnecessary here.

## Configuration and API evidence

No new mechanism selector or cgroup path is needed; provable ownership is a
mandatory safety invariant. Startup/shutdown/kill budgets come from the existing
validated worker fields. HTTP startup reuses the route startup field and divides
the existing total teardown budget into equal TERM and KILL phases. Parser/frame,
process/thread-count and 10 ms reaper responsiveness limits are protocol/safety
bounds, not model/resource deployment choices. The public stop bound covers lock acquisition, send, every receive and the
final guardian wait using one absolute deadline. The guardian handshake is inside
the Linux worker batch/startup deadline and HTTP readiness startup budget.

The selected interpreter is CPython 3.12.10. Local signature/source inspection
confirmed `subprocess.Popen` accepts `close_fds`, `pass_fds`, `start_new_session`,
`stdin`/`stdout`/`stderr`, `env` and `cwd`; it returns the process/pipe interface
wrapped here. `socket.socketpair` accepts family/type/protocol and returns two
sockets. Evidence: `.tmp/review/stdlib-apis.log`. Linux prctl ABI options 36/37,
fork adoption, POSIX signals and waitpid are exercised by mock contracts locally;
their actual Linux behavior must be verified by the skip-guarded CI tests. No
Linux runtime experiment or external documentation retrieval was performed.

## Review and stale evidence

The new module is in FLUX/Qwen HTTP, served and affected worker-service/base hash
scopes. Old reports and dependent authorizations become stale; retain their bytes
and acquire fresh evidence after review. Do not rebind an old report to these
source bytes. See the exact configuration audit and test results in
`tasks/archive/closed-20261231/R2_D5_LINUX_CONTAINMENT_TASK.md`.


## Attempt 2 failure ownership and limits

Caller startup failure uses SHUT_WR, leaving the read half open for terminal
done/reaped proof and guardian exit zero. A LinuxLaunchError retains an unresolved
LinuxOwnedProcess. The editor retains that owner and remains unhealthy; an unknown
failed launch without proof is unhealthy too, and cannot be recertified by an empty
stop. The guardian checks caller EOF with zero-timeout select and MSG_PEEK directly
before Popen. Its control endpoint is non-inheritable, excluded from worker
pass_fds, and the guardian redirects its own stdin/stdout to os.devnull after the
worker inherits them. It retains stderr for bounded diagnostic logging.

Enumeration, procfs or signal errors do not terminate the owner. The single reaper
remembers unreaped direct children, removing identities when waitpid reaps them;
it can still SIGKILL known direct children if a later procfs scan fails. Worker
status is preserved separately across cleanup failure. TERM and KILL share an
absolute shutdown+kill window. If ECHILD/status proof is still unavailable, an
error/cleanup_unverified frame is sent and the guardian remains alive, retrying
direct-child SIGKILL and kernel adoption/reaping until ECHILD. This is not ancestry
polling or a process-group fallback. Retained ownership may outlive the caller's
deadline; no abandonment timer, warm pool or success claim is introduced.

A non-direct descendant behind an ancestor stuck in uninterruptible sleep cannot
be targeted by this direct-child design until it is adopted. SIGKILL cannot force
a D-state task to leave the kernel. A permanently blocked ancestor can therefore
keep the outstanding guardian alive indefinitely. The caller is bounded and
unhealthy/unverified, not successful; an operator must resolve the kernel/device
condition. Ownership is retained as long as the guardian lives. External SIGKILL
of the guardian, kernel failure and external-daemon spawning remain outside the
proof boundary. No Windows mock demonstrates actual Linux recovery.

Only errno ECHILD is completeness; live children and any other errno reject it.
Bounded reason codes identify prctl_unavailable, subreaper_not_set,
procfs_unavailable, handshake_oversize and worker_spawn_failed; unknown diagnostics
map to guardian_error, with no arbitrary host error text on the wire. Setup failures
are tested through real guardian main and caller handshake with mocked kernel and
Popen boundaries. Caller proof also requires the guardian's exit code zero.

Procfs telemetry excludes the current and nested guardian PIDs (exact module argv),
so it measures workers rather than two extra guardian RSS values. Descendant
snapshots remain observational and can race PID exit/reuse; they never authorize
signalling or certify cleanup. Missing children interfaces fail closed. The helper
3600-second ceiling is a safety cap above existing schema maxima, not a hidden
deployment timeout. CPU tests add nested guardians for Ubuntu CI; local Linux
execution is not_run. Other Linux process-group paths are outside D5 as listed in
README and STATUS.

CPython 3.12 socket shutdown/MSG_PEEK, os.dup2/devnull and RLock timeout contracts
are exercised through explicit mock boundaries and platform-neutral socket pairs.
Linux syscall/fd behavior still requires the skip-guarded real-process CI tests.
Review probes and ported copied-source mutant definitions, origin assertions and
per-mutant logs are under .tmp/review/a2-*. Archived reviewer scripts are unchanged;
the ports adjust changed anchors, select current tracked tests, and make permanent
failure doubles finitely recover only after recording unverified ownership.


## Attempt 3 proof state and launch recovery

The caller-side proof is a monotonic latch. `LinuxOwnedProcess` records the first
reason it cannot trust the guardian stream and then refuses `poll`, `wait`, `stop`,
`process_ids`, `terminate`, `kill` and `close` for the rest of its life. These
latch it: an error frame other than the single pre-launch refusal, a malformed or
non-object frame, an unknown kind, a duplicate or post-refusal `ready`, an
unsolicited `ids`/`stopping`, a `done` without `reaped: true` and an integer code,
EOF without proof, an oversize frame and a nonzero guardian exit. A terminal `done`
that arrives afterwards, even one queued directly behind the failure, never
certifies the owner. Valid late traffic is not a violation: a `ready` that arrives
after a handshake deadline, and an `ids`/`stopping` reply to a request that timed
out, are counted through request/reply accounting and drained. An oversize frame
after `ready` is a teardown error; before it, it keeps `handshake_oversize`.

Only `prctl_unavailable`, `subreaper_not_set`, `procfs_unavailable` and
`worker_spawn_failed` may precede `done`, once, before `ready`; the guardian has no
worker then, and it proves an empty tree with `waitpid(-1, WNOHANG)` raising ECHILD
before it sends `done` (pre-launch caller EOF and setup failure both do this). An
unexpected child at that point is reported as `cleanup_unverified` and the guardian
keeps ownership. The guardian's cleanup also remembers the first signal, procfs or
wait error and reports it at ECHILD, so a transient failure is never reported as a
clean teardown; the caller latches on that error frame and the following `done` is
informational only. The retained-owner loop sleeps one 10 ms quantum per
unsuccessful iteration.

One absolute deadline covers lock, send, every receive, guardian exit and terminal
proof for `stop` and `wait`; the final wait is no longer rebuilt from a fresh bound.

`LinuxOwnedProcess.spawn` raises `LinuxLaunchError` for every failure. Its `owner`
is `None` when no guardian exists (invalid bounds, non-Linux, missing SEQPACKET) and
otherwise the single owner, which must be retained unless its cleanup is verified.
`KeyboardInterrupt` and `SystemExit` are re-raised unchanged, and only after the
guardian's cleanup was verified; an interrupt during cleanup hands the owner over.
`check_linux_ownership_setup` attaches the owner to a failed preflight stop.

The editor adapter treats a failure before `spawn` is entered (expired batch
deadline, missing project interpreter, log-open failure) like the Windows path: it
stops with `startup_failed`, stays healthy and can launch again. It stays unhealthy
and refuses empty-stop recertification only when an unverified guardian is held, or
when an unexpected exception escaped `spawn` so that a guardian may exist but is not
held (`_launch_unverified`). `snapshot()` reports a latched owner as alive and never
raises.

Availability tradeoff: a latched owner or an unverified failed launch cannot be
cleared in place. The owning service must be restarted; the guardian then observes
caller EOF and finishes its cleanup. This deliberately prefers never reporting a
failure as success over automatic recovery. Evidence is Windows mock contracts with
real socket pairs and scripted guardians, ported reviewer probes and copied-source
mutants (`.tmp/a3/`). Linux real-process execution, including the real `--parent-pid`
fixture, is not_run locally and runs only in Ubuntu CPU CI.

## Attempt 4 restart exclusion, typed replies and Windows liveness

**Restart exclusion (Sol N1).** Attempt 3 dropped the host GPU lease when the service
exited, although the retained guardian could still be reaping a tree. A restarted
service could then admit new GPU work beside it. The guardian now inherits the
service's lease lock descriptors: `LinuxOwnedProcess.spawn(..., inherit_fds=...)`
passes them through `pass_fds` to the guardian only. The guardian starts the worker
with `close_fds=True`, so the workload never holds them. A `flock` lock belongs to
the open file description and persists while any inheriting descriptor stays open,
including after the service has exited; it drops when the guardian exits, which is
after the `waitpid(-1, WNOHANG)` ECHILD proof. `GpuLease.inheritable_descriptors()`
marks the lease shared and `release()` then only closes the service's copies, because
an explicit `LOCK_UN` would unlock for every holder. `editor_service` binds the
descriptors to the slot's backend (`bind_gpu_lease_descriptors`, resolved by duck
typing) after acquiring and unbinds before releasing; a failed bind releases the lease
and returns the slot.

Result while a retained guardian outlives its service: the successor's lease
acquisition fails closed with the existing `GpuLeaseConflictError` (`dedicated`) or
the bounded `GpuLeaseTimeoutError` (`host_lease`, `lease_timeout_seconds`). Neither
message names the GPU index or the lease path (the lease error type never exposes
the path); the caller knows which GPUs it requested. It never blocks forever and
never admits the work. Operator recovery
is to let the guardian finish (it exits after ECHILD) or to resolve the blocked
kernel or device condition, then retry. Limits: the exclusion exists only for a
service with a `gpu_sharing` profile (without one there is no host-local contract to
enforce, and behavior is unchanged); Windows is unchanged, since the Job kills the
tree with the service and `inheritable_descriptors()` returns nothing there; an
externally killed guardian, a kernel fault and a D-state task remain outside the
proof boundary above. Native lock behavior with a duplicated descriptor as the
inheriting stand-in is tested on the Windows host; the real fork/exec inheritance
test is skip-guarded and runs only in Ubuntu CPU CI (`not_run` locally).

**Typed replies (Sol N2).** The caller keeps a first-in first-out list of the reply
kinds it is owed (`ids` or `stopping`). Each `ids` or `stopping` frame is matched to
its position: a kind that is not the oldest owed reply (for example an `ids` while a
`stop` is outstanding), an unsolicited frame, an `ids` frame with extra keys or with
any value that is not a unique list of positive integers within the owned-process
bound, and a `stopping` or `ready` frame with extra keys all latch the owner
permanently, so a `done` queued behind them cannot certify it. A stale reply to an
earlier timed-out request is still drained, but only when it is itself valid and of
the kind that was owed, and a request is answered only by a reply at or after its own
position in the stream. Tests keep the peer socket open so EOF cannot mask a mutant.

**Windows liveness (Sol N3).** The alive-on-latch handling in `editor_process._owner_alive`
applies only to `LinuxOwnedProcess`. A Windows Job process (`WAIT_FAILED`) and any
other owner propagate their polling errors exactly as on base.

Evidence is Windows mock contracts with real socket pairs and native file locks,
ported reviewer probes (`.tmp/a3/a4-probes.py`) and copied-source mutants
(`.tmp/a3/a4-mutants.py`). Linux real-process execution is `not_run` locally.

## Attempt 5 lease custody, frame typing and failure exit status

**Lease custody through the cleanup-owner chain (A4-N1).** Attempt 4 gave the lease
only to the compute guardian. The HTTP runner guardian above it never held one, yet
its own cleanup SIGKILLs every direct child, including an adopted compute guardian
whose service had exited. The lock then dropped while that guardian's compute tree,
now adopted by the HTTP guardian, could still be alive. Attempt 5 makes every cleanup
owner hold the exclusion until its own ECHILD proof:

- Both HTTP runners spawn their guardian with `lease_custody=True`. That guardian is
  a custody root. Before launching the server it creates an AF_UNIX `SOCK_SEQPACKET`
  pair, keeps the receiving end and passes the other end to the server tree only
  (`pass_fds`, with its number in `IMAGE_CORRECTION_LINUX_LEASE_DEPOSIT_FD`).
- When the served editor spawns a lease-holding compute guardian, `spawn` validates
  the inherited endpoint as `SOCK_SEQPACKET`, removes the variable from the guardian
  environment and passes `--deposit-fd`. Before that guardian launches compute, it
  sends a `deposit` frame with `SCM_RIGHTS` duplicates of its lease descriptors and one
  end of a fresh session pair. It launches nothing until the root answers `held`;
  otherwise it refuses with the pre-launch reason `lease_custody_failed`.
- After its own ECHILD the compute guardian sends `withdraw` on its session. The root
  closes its copies and answers `released`. EOF or any other session event means the
  depositor died or failed. The root then keeps the copies until its own ECHILD, closing
  them only after its bounded cleanup or retained ownership has proven ECHILD.
- The root answers custody traffic in its supervision loop, between cleanup polls and
  during retained ownership (`_pause`), so a depositor never waits on a busy root
  longer than the configured kill bound.
- A custody-offering guardian that itself runs inside a custody tree passes the same
  upward endpoint on, so every deposit in a deeper chain reaches the outermost root.

Bounds and refusals: the root holds at most `MAX_INHERITED_DESCRIPTORS` (100)
deposited descriptors. Each deposited descriptor must be a regular file, and a frame
must match `{"kind":"deposit","leases":N}` exactly with one session plus N
descriptors, without truncated control data. Any refusal closes every received
descriptor and does not stop custody for later depositors. Failure direction: an
unacknowledged withdrawal over-extends the exclusion (logged to the guardian log)
and never shortens it. A stale exclusion shows up as the existing dedicated conflict
or bounded `host_lease` timeout.

Rejected alternatives: taking a lease in the HTTP guardian before launch (the runner
does not choose GPUs, and it would hold them for the whole served lifetime); skipping
SIGKILL for lease-holding children (the reviewer showed this is insufficient without
an ownership protocol, and it leaves cleanup unbounded); a durable admission interlock
file (adds a second persistent lock protocol and cleanup duty).

Residual limits: an externally killed custody root ends its exclusion, which is outside
the proof boundary above. An editor service run directly, without an HTTP runner, has
no custody root. Its compute guardian is then the last cleanup owner and keeps its
inherited copy until its own ECHILD, as in Attempt 4; no project code kills that
guardian. Windows is unchanged because the Job kills the tree with the service. A raw
descriptor number is not a lease-identity proof: `spawn` checks only that it is open,
and the custody root also requires a regular file. Python's `socket.send_fds` and
`recv_fds` (CPython 3.12 `Lib/socket.py`) wrap `sendmsg`/`recvmsg` with
`SCM_RIGHTS`; `recv_fds` returns `(data, fds, msg_flags, address)`, and `MSG_CTRUNC`
in the flags is refused.

**Malformed frames always latch (A4-N2).** `kind` must be a string before any
comparison or set membership. A list or object kind previously escaped as a
`TypeError` without latching. Any other exception raised while classifying a frame
latches the owner as malformed. A pre-launch refusal is accepted only with exactly
`kind`, `reaped` (literal `false`) and `reason`, and a `done` frame only with
exactly `kind`, `reaped` and `code`. `LinuxSetupError` maps a reason of any other
type to `guardian_error`. Tests cover list, object, number and null kinds across every
proof method and repeated calls, and through the real spawn and adapter path: the
adapter keeps the unverified owner and stays unhealthy.

**Failure exit status (A4-N3).** The guardian's exit status records every failure,
independent of control-socket delivery. After reaping, it exits 1 in these cases:
supervision raised, cleanup raised, an unexpected child had to be reaped before any
launch, or a pre-launch refusal could not be delivered. The caller already requires
guardian exit 0 before it certifies, so a lost error frame followed by a delivered
`done` no longer certifies a failed attempt.

**Descriptor floor (A4-N4).** Lease descriptors must be at least 3 at both
`bind_gpu_lease_descriptors` and `spawn`. A lease opened while a standard stream was
closed lands on 0, 1 or 2, where the guardian's stdio remapping would replace it or
the worker would inherit it. Such a lease is refused with a precise error instead of
being duplicated: duplication would create a second descriptor that the lease object
does not own or release. The guardian re-validates `--lease-fds` and `--deposit-fd`
(no standard stream, no control endpoint, no duplicate) before supervision.

**Lease directory locality (Opus P3-2).** On Linux `gpu_lease_manager_from_settings`
reads `/proc/self/mountinfo`, takes the longest containing mount point (later
overmounts win) and refuses known network or cluster filesystems: NFS, CIFS/SMB,
Ceph, GlusterFS, Lustre, 9p, AFS, sshfs, GFS2, OCFS2, BeeGFS, GPFS and NCP. On those,
`flock` is emulated or not coherent between holders. An unreadable or malformed mount
table fails closed. Filesystem types outside the list, including other FUSE types,
are not detected; the lease directory must be on a local filesystem.

**Poll lock (Sol A4 appendix).** `LinuxOwnedProcess.poll()` now takes its lock within
the configured kill bound, which also covers any terminal-proof read. The audit claim
that every proof call is bounded is therefore true for `poll` as well.

Evidence: Windows mock contracts with real socket pairs and native file locks, custody
seam doubles, author probes (`.tmp/a5/a5-probes.py`), archived reviewer probes run
statement by statement (`.tmp/a5/run-reviewer-probe.py`) and copied-source mutants
(`.tmp/a5/a5-mutants.py`). Linux real-process execution is `not_run` locally. That
covers the nested custody kill, the nested restart, the real custody seams, the
closed-stdin refusal and the local mount check.

## Attempt 6 decoder bounds, custody refusals, abandonment and pacing

GPT-6.1 Sol's Attempt 5 review found five gaps (A5-N1 to A5-N5). Attempt 6 closes
them as follows.

**Bounded frame decoding (A5-N1).** A 40 KB frame such as `{"kind":[[[...]]]}` is under
the 128 KiB frame cap (`MAX_CONTROL_BYTES = 131_072`), but CPython's `json.loads`
raised `RecursionError`. That error
escaped the parent's latch, so a queued `done` could certify later. Every private JSON
frame is now decoded by `_decode_frame`. It refuses nesting deeper than
`MAX_FRAME_NESTING` (2) before calling `json.loads`. The deepest valid frame,
`{"kind":"ids","ids":[...]}`, has depth 2. The structural scan skips brackets inside
strings and escaped quotes, and decodes directly when the frame has at most two
brackets. `_receive` latches every `Exception` from decoding or classification as
"malformed". It latches a `ProcessOwnershipError` even if `_classify` did not, and it
latches before re-raising any interrupt. The guardian uses the same decoder for caller
commands, `--argv` (which must be a list) and `--lease-fds`.

**Custody refusals never escape (A5-N2).** The custody root no longer decodes depositor
input as JSON. A deposit must match the exact wire bytes
`{"kind":"deposit","leases":N}\n` (`DEPOSIT_FRAME.fullmatch`). `_accept` and
`_session_event` turn any `Exception` into a refusal or an orphaned deposit, and every
received descriptor of a refused deposit is closed. A deposit is recorded as held
before `held` is sent, and its entry is removed again if that send fails. A failed
endpoint receive stops further deposits but keeps every held deposit. `_pause` absorbs
any custody failure and still sleeps out the quantum. The cleanup `except` that leads
to retained ownership now catches every `Exception`. The guardian therefore keeps
SIGKILLing and reaping until ECHILD whatever a depositor sends.

**Abandonment rechecked before launch (A5-N3).** The deposit acknowledgement can block
for up to the kill bound. After that wait and before `Popen`, the guardian now checks
for a pending SIGTERM/SIGINT and, when custody is set, probes the caller for EOF.
`_caller_closed` treats a failed probe as closed. Either condition raises the new
pre-launch reason `launch_abandoned`. `main` then reports it, proves ECHILD of the
never-launched tree, releases the custody deposit, sends `done` and exits 0 only if the
refusal was delivered. The caller certifies only that verified empty tree.

**Pacing (A5-N4).** A `select` timeout is only an upper bound: a continuously readable
custody socket returned at once and removed the reaper quantum. The custody pause now
serves at most one message per readable socket, then sleeps until an absolute deadline
of one quantum. The supervision loop computes an absolute tick at the start of each
iteration. Custody-only traffic then waits on the caller alone for the rest of that
tick and is never read as a command.

**One absolute custody deadline (A5-N5).** The `SCM_RIGHTS` send previously had no
bound. The `held` read then got a fresh full kill bound. The upward endpoint's open
file description is shared with the service and its other guardians, so its blocking
mode is never changed. Each send uses the per-call `MSG_DONTWAIT` flag (corrected in
Attempt 7, below, to reach `sendmsg`). A full queue
is retried at the reaper quantum until one absolute deadline, and a short send is
refused. The acknowledgement read gets only the time left. The withdrawal send and its
reply share one deadline as well. Any failure is `lease_custody_failed` (deposit) or
an unacknowledged withdrawal that over-extends the root's copy (release).

Evidence: Windows mock contracts with real socket pairs, real descriptors and
explicit kernel doubles, the GPT-6.1 Sol Attempt 5 probes rerun in bounded
subprocesses (`.tmp/a6/sol61-rerun.py`), and copied-source mutants
(`.tmp/a6/a6-mutants.py`). Three new Linux-only tests are `not_run` locally: real
`SCM_RIGHTS` refusal without descriptor leaks, a full deposit queue refused within the
kill bound, and real end-to-end abandonment during a delayed `held`.

## Attempt 7 per-call flag reaches sendmsg

GPT-6.1 Sol's Attempt 6 review found that the `MSG_DONTWAIT` flag never reached the
kernel (A6-N1). CPython 3.12's `socket.send_fds(sock, buffers, fds, flags=0,
address=None)` (installed `Lib/socket.py`, read for this fix) calls
`sock.sendmsg(buffers, [(SOL_SOCKET, SCM_RIGHTS, array("i", fds))])` and passes neither
`flags` nor `address`. The deposit send therefore stayed blocking on the shared upward
endpoint: a full queue could block the guardian before its deadline or caller-EOF check.
The Attempt 6 test replaced `socket.send_fds` with a stub that recorded the argument, so
it passed without proving the flag took effect.

`_send_fds` now calls `sock.sendmsg([data], [(SOL_SOCKET, SCM_RIGHTS,
array("i", descriptors))], MSG_DONTWAIT)` itself. The absolute-deadline retry on
`BlockingIOError` and the short-send refusal are unchanged. The other descriptor-passing
call, `socket.recv_fds`, also drops its `flags`, but none are passed. It reads only after
`select` reports the root endpoint readable, and `MSG_CTRUNC` comes back in the returned
flags. The withdrawal and acknowledgement paths use `sendall`/`recv` with socket timeouts
on private session sockets, not these wrappers.

Tests spy on the socket object's own `sendmsg`. The wrapper is replaced by the installed
stdlib `send_fds` compiled verbatim, so a regression to the wrapper fails with flags 0.
A full-queue test runs the real `deposit -> _send_fds_until -> _send_fds -> sendmsg`
path. A Linux-only test fills a real `SOCK_SEQPACKET` queue and spawns a real guardian
inside an owned child with a 60 s hard timeout. It expects `lease_custody_failed`, a
verified never-launched tree, no compute marker and the shared endpoint still blocking.
That test is `not_run` locally.
