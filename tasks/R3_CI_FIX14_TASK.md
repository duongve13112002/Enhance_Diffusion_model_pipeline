# R3-CI-FIX14: Ubuntu serial_lifecycle editor crash-path flake

R-IDs: R-261 (CI green before the GPU round). Decisions 111, 130, 259, 261. Sibling: `tasks/R3_CI_FIX8_TASK.md` row 3 and its fix round 1.

## Step 0 (trivial, no stop)

Unknowns: none blocking. One assumption (kernel behaviour, below). Plan: trace the `ConnectionResetError` to its raise site, write a red mock test that injects the reset at each point of the control stream, fix the class in `LinuxOwnedProcess._receive`, sweep the other `recv` sites, mutate the fixed lines, run the checks once.

## Configuration impact

None. No new setting, path, model, device, worker or retry value. Deadlines still come from the configured `shutdown_seconds` and `kill_seconds`. The only new state is a private boolean on the owner (`protocol-bound`).

## Facts

CI run 38984751051 (`e3a8a804`), Ubuntu shard 4: `test_editor_process.py::test_crash_corrupt_oom_and_hang_are_reaped_then_recover[crash-EditorWorkerProtocolError]` raised `LocalEditorError: Editor compute cleanup is unverified.` (`editor_process.py:1266`). The chain: `EditorWorkerProtocolError: editor worker closed an incomplete frame`, during whose handling `ConnectionResetError: [Errno 104]` occurred, which is the direct cause of the `LocalEditorError`. The other three parameters and the main pass passed.

## Root cause (product bug, not a leak)

1. The crash path: the editor reader sees a truncated frame, and `_stop` runs inside that `except`. `_stop` calls `process.poll()` and `process.stop()` on the `LinuxOwnedProcess`.
2. The worker has crashed, so the guardian (`_supervise`, `linux_process_ownership.py:1367-1420`) reaps it, breaks its loop, sends `done`, returns and `main()` closes the control socket. `stop()` races that: it sends `{"kind":"stop"}` (or an earlier `ids` request is still unread) just before the guardian exits.
3. The guardian closes its end with that command still in its receive queue. On Linux, closing an AF_UNIX SOCK_STREAM/SOCK_SEQPACKET end with unread data sets `sk_err = ECONNRESET` on the peer; the peer's next `recv` returns that error once (it clears the error) and the frames the guardian had already queued, including `done`, are readable afterwards. This kernel behaviour is from the source of `unix_release_sock` and `__skb_try_recv_datagram`, recalled and not run here: **assumption** (no Linux, no WSL here; the CI traceback is consistent with it).
4. `LinuxOwnedProcess._receive` called `self._control.recv(...)` bare. `_request` guards only the `_send` against `BrokenPipeError`/`ConnectionResetError`. The raw `ConnectionResetError` escaped from `_receive`, through `stop()`, into `_stop`'s `except BaseException`, which reported "cleanup is unverified". Nothing was latched, but the stop was abandoned although the proof was queued and the guardian had exited cleanly. The same unguarded read is reached by `poll()`, `wait()`, `terminate()`, `kill()`, `process_ids()` and the launch handshake.
5. Why only some runs and only `crash` (and the FIX8 sibling): the guardian exits on its own only when the worker dies by itself, so the window between the guardian's last command read and its close is hit only when the editor's stop races a worker death. The `hang`, `oom` and `malformed` modes stop a live worker, where the guardian reads the command and answers `stopping`.

It is not a real leak: the guardian exited 0 with a valid proof queued. Fail-closed is unchanged for a missing proof.

## Fix (class: a transport error reported out of order with queued frames)

`_receive` now treats the first `ConnectionResetError` of an owner as "the peer closed; keep reading". The next `recv` returns the queued frames (the proof then certifies through `_accept_done` and `_finish`) or EOF, which still latches "Linux ownership proof is absent". A second reset latches ("control channel was reset twice"): the kernel reports the close once, so a repeat is not that report, and the loop is bounded. The new `_reset_seen` field is the only state. No other socket call is changed.

Sweep of every `recv` in `src/`: `linux_process_ownership.py:508` (fixed, the only reader of the owner's control socket, so every proof reader is covered), `:1105`, `:1130`, `:1246`, `:1293` (guardian/custody side, all inside `except OSError`/`Exception` handlers that fail to a safe state), `:1323` (guardian pre-launch peek, nothing is queued towards the caller yet), `:1385` (guardian command read: a reset there means the caller closed with unread guardian frames, i.e. the caller is gone; it reports `failed` and exits 1, which the caller would latch), `b3_cluster_smoke.py:1597` and `images_edit_qualification.py:1777` (HTTP sockets, unrelated).

## Tests (red first)

Added to `tests/unit/test_linux_process_ownership.py` (`StopHarness` replies may now be exceptions, raised by `recv` at that point of the stream):
- `test_a_peer_reset_before_a_queued_proof_still_certifies_mock[poll|wait|stop x position]`: the reset is inserted before each frame of the stream a healthy guardian leaves queued; the verdict must be identical (certified, not latched).
- `test_a_peer_reset_before_a_reply_is_not_a_latch_mock[process_ids|terminate|kill]`.
- `test_a_peer_reset_followed_by_no_proof_still_latches_as_absent_mock[6 readers]`: fail closed, reset then EOF.
- `test_a_second_peer_reset_latches_the_owner_mock[6 readers]`: also a later call refuses as permanently unverified.

Red run on the unfixed code: 19 failed (the raw `ConnectionResetError` of the CI log), 0 passed. Green after the fix: 19 passed.

## Checks (each once, on these bytes)

- Mutants (scratch copy, focused `-k peer_reset`, baseline M0 19 passed): M1 flag never set 1 failed (killed); M2 reset latches immediately 1 failed (killed); M3 `except BrokenPipeError` 1 failed (killed); M4 inverted guard 1 failed (killed); M5 second-reset guard removed 1 failed (killed).
- `ruff check src tests scripts`: `All checks passed!`. `ruff format --check src tests scripts`: `1224 files already formatted`. `flake8 src tests`: no output. `mypy --platform win32` and `--platform linux`: `Success: no issues found in 370 source files` each.
- pytest `-n 2` (`test_ci_*`, `test_text_encoding_guard`, `test_linux_process_ownership`, `test_editor_process`, through the slot limiter, `ANTHROPIC_*` unset): `520 passed, 33 skipped`. The skips are the existing `.venv`-absent editor tests of a worktree, which include the failing CI test; they do not exercise the fix.
- `not_run`: any real Linux execution of the crash test (no Linux/WSL here; Ubuntu CI is canonical and the kernel behaviour in cause 3 is an assumption until it passes there), the full suite, GPU, network.

## Configuration audit

| Item | Class | Evidence |
|---|---|---|
| `_reset_seen` (one tolerated reset per owner) | `protocol-bound` (the kernel reports the close once) | second-reset test |
| `shutdown_seconds`, `kill_seconds` and all deadlines | `configurable`, unchanged | existing bound tests |
| Latch messages | `protocol-bound` | refusal tests |

No service or backend changed; nothing new is user-configurable, so no override test applies; the refusal tests are the three fail-closed tests above.

## Report

**Current status:** fixed in the worktree, uncommitted; the PM commits. Scratch under `.tmp/r3-ci-fix14/` removed (see end).

**What the next agent must do:** read the next Ubuntu run for `test_crash_corrupt_oom_and_hang_are_reaped_then_recover[crash-...]` and `test_transient_process_reaps_each_generation_and_recovers`. If either still fails with a different chain, the kernel assumption in cause 3 is wrong; dump the exact `recv` outcome sequence first.

**What must not be repeated:** reading the control socket without treating a reset as ordered before queued frames; testing a Linux-only race by local repeats on Windows (the mock stream test is the evidence).

**Out of scope, seen:** the guardian-side `recv` at `:1385` is unguarded for `ConnectionResetError` (caller gone; exits 1, safe).
