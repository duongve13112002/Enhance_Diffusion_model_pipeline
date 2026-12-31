> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX14 review (Sonnet 5.5, fresh, single pass, decision 112)

Scope: `git diff 0f902d91 ed20ffc7` (`linux_process_ownership.py`, its unit test file, `tasks/R3_CI_FIX14_TASK.md`). R-261. Read-only except this file.

## Step 0 (read-only role)

Unknowns: whether the kernel really reports ECONNRESET ahead of queued frames on this socket type (no Linux or WSL here). Plan: identify the socket type, trace every reader and sender of the control socket, prove the fail-closed paths from `_finish`/`_accept_done`/`_classify`, rerun the new tests against the reverted code, mutate, then rate. Finish line: verdict plus findings table.

## Verdict: READY (no P0-P2). Three P3 notes, none blocking.

## 1. Root cause

- **Socket type:** `socket.socketpair(AF_UNIX, SOCK_SEQPACKET)` at `linux_process_ownership.py:397`. Not TCP, not SOCK_STREAM. The guardian wraps the same pair's child end (`main()` line 1435).
- **Kernel path, from recollection, not run (no Linux here; `not_run`):** `unix_release_sock` (net/unix/af_unix.c) sets `sk_err = ECONNRESET` on the peer of a SOCK_STREAM or SOCK_SEQPACKET socket when the closing socket's receive queue is non-empty. SEQPACKET `recvmsg` goes `unix_seqpacket_recvmsg` -> `unix_dgram_recvmsg` -> `__skb_recv_datagram` -> `__skb_try_recv_datagram` (net/core/datagram.c), which calls `sock_error(sk)` before it looks at the queue. So the error comes first, is cleared by `sock_error`, and the queued frames follow. The claim is right for SEQPACKET. It would be wrong for SOCK_STREAM (`unix_stream_read_generic` takes the queue first and reports `sk_err` only when the queue is empty), so the task file's "SOCK_STREAM/SOCK_SEQPACKET" wording lumps two behaviours (P3-3).
- **Does the CI chain fit?** Yes. `editor worker closed an incomplete frame` is the editor's worker stdout reader (a different channel); the `ConnectionResetError: [Errno 104]` came during `_stop`. ECONNRESET cannot come from a pipe, and the owner's only socket reader is `_receive` (line 508); its only sender, `_send` at 647, already swallows reset and broken pipe. The unread command is the `stop` from `_stop`: in the crash race `process.poll()` (editor_process.py:1221) still sees the guardian alive, `stop()` sends `stop`, and the guardian has already left its loop (`code is not None`, line 1370), so it sends `done` and exits with `stop` unread. The `_enforce_process_memory` `ids` sample (editor_process.py:637) is a second source of unread commands, but only when `max_process_rss_bytes` is set; the fixture default is `None`, so it is not the CI cause.
- **If the theory were wrong:** a reset reported with an empty queue would now latch `proof is absent` (fail closed) and the CI test would still fail, with `ProcessOwnershipError` instead of a raw reset. The fix cannot certify or hide anything on that branch, so a wrong theory costs a red CI run, not safety.
- **FIX8 row 3 sibling:** the FIX8 graceful `wait(timeout)` then `stop()` path sends `stop` to a guardian that is about to exit, the same race, and it goes through `_request`, so it is covered.

## 2. Fail-closed (probed by reading and by test)

Certification needs `_done_received` (set only by `_accept_done`: kind `done`, exactly `{kind, reaped, code}`, `reaped is True`, int `code`) and `_process.wait()==0` in `_finish`. The new `except` only skips one `recv`; it touches neither flag, `_buffer` nor `_pending_replies`.

| Case | Outcome | Evidence |
|---|---|---|
| reset, EOF | latch `proof is absent` | `test_a_peer_reset_followed_by_no_proof_...` x6 |
| reset, reset | latch `reset twice`, later calls refuse | `test_a_second_peer_reset_...` x6 |
| partial frame buffered, reset, rest | `_buffer` kept, frame decoded normally | reasoned (`_buffer` untouched on reset) |
| reset, garbage or oversize | `_decode_frame`/`_classify`/size check latch | reasoned; same code as the no-reset path |
| reset, frame of another stage (ready twice, unsolicited `ids`/`stopping`, wrong reply kind) | `_classify` latches | reasoned; `_pending_replies` unchanged by the reset |
| reset, invalid `done` or guardian exit != 0 | `_accept_done`/`_finish` latch | reasoned |
| reset, valid `done`, exit 0 | certifies | the intended case, `...still_certifies_mock` x4 |
| deadline during the retry | `LinuxDeadlineError` from `_remaining`, transient, flag already spent, queued `done` readable next call | reasoned |

No wrong certification found. The loop is bounded (second reset raises).

## 3. Class sweep

- **Readers of the owner socket:** only `_receive` reads it, and `poll`, `wait`/`_wait_until`, `stop`, `terminate`, `kill`, `process_ids` (all through `_request`), `_finish` and the launch handshake (`spawn` line 448) all go through it. Tests cover the six public readers; the handshake is covered by the same code but has no reset-injection test (P3-2 sibling).
- **Sibling parameters:** `crash` is the one that stops a dying worker with a command in flight. `hang`/`oom`/`malformed` stop a live worker, where the guardian reads the command and answers `stopping`. `test_transient_process_reaps_each_generation_and_recovers` sends no command on the normal path (stdin close, then `poll`), so it has no unread-command window unless the FIX8 timeout path fires, which is covered.
- **Guardian side:** reading `control.recv` at line 1385 is left unguarded. A reset there needs the owner to have closed its end with unread guardian frames. The owner closes its end only in `close()` (after verified proof) or in the failed-launch path, so the owner is gone; the guardian then takes the `except Exception` branch, still runs `_cleanup`, and exits 1. Leaving it is correct. Custody-side reads (lines 1105, 1130, 1246) sit in `except OSError`/`Exception` handlers that fail to a safe state (setup refusal, kept exclusion). Line 1293 and 1323 are `MSG_PEEK` probes that treat failure as "caller closed".
- **Sender side:** `sendall` on a socket with a pending `sk_err` raises ECONNRESET (and clears it); `_request` already swallows it, then `_receive` reads the queued frames. Unchanged and consistent.
- **Windows:** the change is inside `LinuxOwnedProcess`; `WindowsOwnedProcess` and the Job path are untouched.

## 4. Tests

- Suite from the worktree through `test_slot` (`ANTHROPIC_*` cleared, `-o pythonpath=<worktree>/src`, `-p no:cacheprovider`): `tests/unit/test_linux_process_ownership.py` + `tests/unit/test_editor_process.py`: `457 passed, 31 skipped in 4.02s`. The skips include the real-child editor tests (they need the project-root `.venv`, absent in a worktree) and the Linux real-process tests: `not_run`.
- Red on old code (scratch copy, fix reverted to a bare `recv`; `image_correction.__file__` confirmed under the scratch tree): `-k peer_reset`: `19 failed, 439 deselected`. Matches the author's claim. All 19 tests are green on the fixed code in the run above.
- Mutants (scratch copy of the fixed code, `-k peer_reset` unless noted):
  - M-b, reset returns a synthetic `done` frame (certifies on reset): killed, `12 failed, 7 passed`.
  - M-c, `except ConnectionError` (widened to broken pipe / aborted): **survived**, full file `444 passed, 14 skipped` (P3-2).
  - M-d, second reset re-raises the raw error instead of latching: killed, `6 failed, 13 passed`.
  - The author's M1-M5 were not replayed (`not_run`, their target lines are unchanged).
- Scratch tree `.tmp/fix14-review/` removed with `Remove-Item -LiteralPath` (no reparse points found first).
- Gaps in the pinning are P3-1 and P3-2 below.

## 5. Docs and task file

No `TODO`. Comments in `_receive` are accurate for SEQPACKET. The task file's numbers match my reruns (19 red). Notes: its "Scratch ... removed (see end)" has no such line at its end (cosmetic); `docs/note/N050-linux-editor-subreaper-ownership.md` and `docs/editors.md` describe the ownership protocol and say nothing of the reset ordering, an acceptance-time doc item for the PM (decision 113), not a defect of this attempt.

## Findings

| ID | Sev | Bug class | Location | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| P3-1 | P3 | assumption not pinned | `tests/unit/test_linux_process_ownership.py` (new tests) | The kernel ordering (ECONNRESET before queued frames on SEQPACKET) is only assumed; all 19 tests inject the reset with a mock. A Linux-only real `socketpair(AF_UNIX, SOCK_SEQPACKET)` test is deterministic, no race: parent `send(b"x")`, child `send(done)`, `child.close()`, then parent's first `recv` should raise `ConnectionResetError` and the second return `done`. | If the theory is wrong the next Ubuntu run fails with a different chain and nothing in the suite says why. | Add that test under `skipif(sys.platform != "linux")`, like the existing "Linux real-process CPU CI; locally not_run" tests, plus an end-to-end `LinuxOwnedProcess` check on it. | reasoned |
| P3-2 | P3 | test gap | same file | Nothing pins that only ECONNRESET is tolerated (M-c survived), and no reset-injection test covers the `spawn` handshake read or a reset followed by a stale frame. | None today (a recv cannot raise `BrokenPipeError` on this socket in practice; the other paths share `_receive`'s classifier). | Optional: one test with `BrokenPipeError`/`ConnectionAbortedError` from `recv` expecting the raw error, one with reset then a stale `ids` frame expecting a latch. | reproduced (M-c) |
| P3-3 | P3 | doc accuracy | `tasks/R3_CI_FIX14_TASK.md` Root cause 3 | "AF_UNIX SOCK_STREAM/SOCK_SEQPACKET ... frames ... readable afterwards" treats both as the same; for SOCK_STREAM the queued data is read first and the error only on an empty queue. Only SEQPACKET is used. | None. | State "SOCK_SEQPACKET" and cite `__skb_try_recv_datagram`'s `sock_error` first. | reasoned |

Sibling forms probed: reset at each stream position (tests), reset then EOF/second reset (tests), partial buffer, garbage, other-stage frame, invalid `done`, non-zero guardian exit, deadline expiry mid-retry, sender-side reset, guardian-side reset, custody reads, the `ids` sampling source, Windows owner.

## Coverage table

| Dimension | Result |
|---|---|
| Correctness / root cause | Consistent with the socket type and the CI chain; kernel theory from recollection (`not_run`), failure mode on a wrong theory is fail-closed |
| Fail-closed / evidence binding | Clean: certification only via validated `done` plus exit 0 |
| Edge and failure paths | Clean (table in section 2) |
| Concurrency / lifecycle | Clean: one new boolean under the owner's `RLock`; guardian read left correctly |
| Security / secrets | Clean, nothing touched |
| Configuration audit | Clean: no new setting; `_reset_seen` is protocol-bound |
| Tests | Red on old code (19 of 19), 2 of 3 mutants killed, gaps P3-1/P3-2 |
| Platform | Windows path untouched; Linux real run `not_run` (CI is the canonical check) |
| Docs / task file | Accurate apart from P3-3 and the cosmetic scratch line |

READY. Remaining proof is the next Ubuntu run (`crash-EditorWorkerProtocolError`, `test_transient_process_reaps_each_generation_and_recovers`).
