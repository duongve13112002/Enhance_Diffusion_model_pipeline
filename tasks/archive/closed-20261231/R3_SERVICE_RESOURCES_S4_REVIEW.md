> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SERVICE-RESOURCES review: B0+S0 (`c0cc78f5`) and fix round + S4 (`b19684c3`)

Reviewer: Claude Opus 5.5, the second of two fresh reviewers (Gemini reviewed first). Read-only except for this file. Decisions 364, 366, 371, 315, 112, 130; R-254, R-255.

## Step 0 (read-only role: stated here, then continued)

- Unknowns: (1) whether the S4 call sites pass an already-resolved `database_path` (decides Gemini P1); (2) whether a closed service can be started again in the same process; (3) whether the CUDA context of an idle `time_shared` process counts against admission; (4) whether `/ready` readings change only when they expire. No user question: all four are answerable from code or the design notes.
- Plan: read the four B0/S0 modules, `store_instance.py`, `store_interfaces.py`, the config and seam diffs, the task file and both design notes; run the 4 changed test files once; probe each suspicion on a scratch copy; run at most 3 mutants; report.
- Finish line: this file has findings with evidence, the status of Gemini's two S4 findings, a coverage table and a verdict.

## Verdict: **RETURN**

Four P2 defects block. F1 is the data-loss class that S4 exists to prevent. F2 is a sibling of fix-round F1 that the fix did not catch. F3 contradicts the module's own fail-closed claim. F4 is an admission rule that admits a set its runtime check then refuses.

## Findings

### F1 P2 (blocks: data loss): restarting a closed service recovers without the lock
- **Where:** `src/image_correction/generation_pipeline.py:1252-1255` and `:1366-1367`; `src/image_correction/correction_jobs_api.py:489-492` and `:627-628`.
- **Root cause:** the hold is taken only `if self._instance is None`. Close calls `release()` but keeps the released hold object. A later `start()` / `recover()` on the same object therefore skips the lock and runs `recover_interrupted`. Neither method checks `_closing`.
- **Exact input (reproduced):** probe `test_probe_generation_restart_after_close_recovers_without_the_lock`:
  1. `make_service`, then `start()`, then `aclose()`.
  2. Create a job, then let a child process hold `jobs.sqlite3.instance.lock`.
  3. Call `start()` again.
- **Observed:** no `ServiceInstanceConflictError`. The other process's live job became `failed`. The correction probe behaves the same way: `recover()` after `close()` reached `recover_interrupted` (`recoveries == 2`) while another process held the lock.
- **Expected:** the conflict error is raised and the live job is untouched.
- **Reachability:** re-entering the lifespan of the same app object, or any in-process restart of the same service. The `store_instance` docstring names in-process restart as a supported case, and `start()` documents that it can be called a second time. A single-lifespan uvicorn process does not hit this path.
- **Minimal fix:** take the lock when `self._instance is None or not self._instance.held`, or set `_instance = None` after release. Add a tracked test for the reproduced sequence at both seams.
- **Bug class:** a cached capability object outlives its revocation (lifecycle). Siblings probed:
  - both seams: affected;
  - `StoreInstanceHold.release`: idempotent, fine;
  - `_HELD` registry: fine;
  - the knowledge store: has no recovery, so not applicable.

### F2 P2 (blocks): false give-up on a fresh refusal; readings refresh before they expire
- **Where:** `src/image_correction/service_dispatch.py:219-229` (`_usable_from`) and `:214-216`. The wait contract in the `DispatchChoice` docstring (`:158-165`) has the same gap.
- **Root cause:** a fresh reading that does not admit (saturated, not ready) blocks the endpoint until `read_at + ttl`. That treats expiry as the only way a reading can change. The client polls `/ready` every `capacity_poll_seconds` (scaling note section 5: poll 2 s, TTL 6 s), so a new reading can admit much earlier. This is the same class as fix-round F1: the earliest usable time is modelled from too few events.
- **Exact input (reproduced):** one endpoint with `requests_free=0, saturated=True`, `read_at=100.0`, `in_flight=0`. Call `choose_endpoint(now=100.5, deadline=103.0, ttl=6.0)`.
- **Observed:** `DispatchChoice(endpoint=None, retry_at=106.0, deadline_exceeded=True)`. The request is abandoned 2.5 s early, although the 102.0 poll could admit it. When the deadline is far away, the caller waits until expiry: a new reading is not a wake-up event in the contract.
- **Expected:** no `deadline_exceeded` while a refresh can arrive before the deadline. A new reading wakes the waiter.
- **Minimal fix:** either let `_usable_from` treat a fresh refusal as changeable at the next poll (pass `capacity_poll_seconds` in), or not count a refusal as a time-bound block at all. Add "a new reading arrives" to the wake-up events. Extend the property oracle, which shares the same expiry-only model, with refreshed readings.
- **Siblings:**
  - a `cooldown_until` set from `Retry-After`: correct to honour, class 17;
  - `sent_since_reading` exhausting `free_now`: same expiry-only treatment, same fix.

### F3 P2 (blocks): Linux store locality is a denylist; unknown network filesystems pass as local
- **Where:** `src/image_correction/store_instance.py:139-152`, which reuses `gpu_lease._NETWORK_FILESYSTEMS` (`gpu_lease.py:87-107`). It contradicts the module claim at `store_instance.py:15-17` ("Locality that cannot be verified is refused (fail closed)") and the allowlist invariant of decision 130. The Windows branch is an allowlist (`{2,3,6}`).
- **Exact input (reproduced):** a mountinfo line `... /srv/project/runs rw - <kind> remote:bucket rw`, then `require_local_linux_mount("/srv/project/runs/store")`.
- **Observed:** admitted as local for `fuse.rclone`, `fuse.s3fs`, `fuse.juicefs`, `fuse.ceph-fuse`, `virtiofs` and `fuse.gcsfuse`. For FUSE filesystems without a distributed flock, the kernel grants the lock on each client, so two hosts can both recover the same store.
- **Expected:** a filesystem type that is not known to be local is refused.
- **Minimal fix:** an allowlist of local types (for example ext2/3/4, xfs, btrfs, zfs, f2fs, tmpfs, overlay), refusing everything else and every `fuse.*` type. List the allowlist in the docstring.
- **Sibling:** `gpu_lease.require_local_lease_directory` (`gpu_lease.py:690`) has the same denylist. It predates this change: a separate task, or fold it into B2.

### F4 P2 (blocks): `time_shared` admission ignores the resident CUDA contexts of idle members
- **Where:** `src/image_correction/resource_admission.py:193-199`, the module docstring `:9-12`, and `GpuBudgetClaim` (no `release_proof`).
- **Root cause:** the static rule is `max(time_shared need) <= total`. A `time_shared` member with `release_proof: allocator_zero` keeps its process, and so its CUDA context, after unload. The audit note defines the reserve as "per worker process headroom for its CUDA context" (`docs/note/R3-service-resources-audit.md:64`), and CLAUDE.md section 8 says clearing a cache does not prove VRAM release. The lease holder therefore shares the board with every idle member's reserve. That holds equally when a `budgeted` group alternates with idle `time_shared` processes.
- **Exact input (reproduced arithmetic):** on an 8 GiB board, `a`: `time_shared` 7 GiB + 1 GiB, and `b`: `time_shared` 6 GiB + 1 GiB.
- **Observed:** `admit_static` admits (peak 8 GiB). After `b` has served once, `admit_free(7 GiB, 1 GiB, free = 8 - 1 GiB)` is `False`, so `a` is refused at every start until `b`'s process exits. Static and free-memory admission disagree. The CUDA-context premise is reasoned from the cited sources; no GPU was run.
- **Expected:** static admission charges, on each GPU, the holder's `workers * (budget + reserve)` plus `workers * reserve` of every other member that keeps its process (`allocator_zero`). Alternatively, `time_shared` requires `release_proof: process_exit`. Both are a rule choice for the PM, before B2 builds on it.
- **Siblings:**
  - `exclusive`: alone, fine;
  - `budgeted` sum: counts its own reserves, but not idle `time_shared` contexts;
  - `allocator_fraction`: per-process, consistent.

### F5 P3: `HealthBody` refuses the design's `/health` bodies
- **Where:** `src/image_correction/service_signals.py:106-118` versus `docs/note/R3-service-scaling-design.md:23`.
- **Observed (reproduced):** the design's 200 body `{"status":"ok","service","protocol_version"}` raises `ValidationError`, because `reason` is required even when null. The model also requires `service` and `protocol_version` on 503, which the design omits.
- **Minimal fix:** align the model or the design note before S1 adoption.

### F6 P3: idempotent pure-compute resend count differs from the design
- **Where:** `src/image_correction/service_dispatch.py:76-82` versus the scaling note `:119`.
- **Observed (reasoned):** the design allows "one retry on another endpoint" after a started-then-lost response. The code re-sends after every ambiguous attempt, to any endpoint (including the same one), up to `max_endpoint_attempts`. There is no spend, but the contract differs.
- **Minimal fix:** align the code or the note.

### F7 P3: the per-worker-process budget decision is documented inconsistently
Code and tests apply `workers_per_gpu * (budget + reserve)` consistently. The documents disagree:
- `tasks/R3_SERVICE_RESOURCES_TASK.md:122` still says "budget = service total on that GPU" (stale, pre-fix-round).
- The audit note at `:97` says "sum over members of `workers_per_gpu * (budget + reserve)` <= total". The code instead takes `max(time_shared peak, budgeted sum)`, and the 8 GB example at `:101` contradicts a plain sum.
- The `resource_admission.py:16-18` docstring says "members add up (`sum`, PM answer Q3)" right after describing the max/sum split.

Minimal fix: one wording, at acceptance (decision 113).

### F8 P3: lock release on a failed startup relies on GC or process exit; the two seams differ
- **Where:**
  - the correction lifespan calls `await dispatcher.recover()` before its `try` (`correction_jobs_api.py:865`), so a refused recovery never reaches `dispatcher.close()`;
  - the generation lifespan calls `service.start()` before its `try` (`generation_jobs_api.py:391`);
  - generation `aclose` releases only after the corrector and stages close cleanly (`generation_pipeline.py:1363-1367`), while correction releases in a `finally` (`:622-628`).
- **Effect (reasoned):** uvicorn exits on a startup failure, so the OS drops the lock. In-process holders stay pinned until garbage collection.
- **Minimal fix:** release on the startup failure path, and pick one release-on-failed-close policy for both seams.

### F9 P3: test gaps on the lock
- Reviewer mutant R1 (the `_HELD` entry kept after the last release) survived `test_store_instance.py` on Windows: 70 passed, 1 skipped. No tracked test takes, releases and re-takes the lock in one process. Under that mutant a re-hold would fail as "replaced", or be checked against a reused descriptor number.
- The replaced-file check runs on Linux CI only.
- The first run of this mutant reported `1 error in 5.49s`. The cause was not captured. A rerun on the same bytes gave 70 passed. This may be a flaky test in the file; the rerun was diagnostic, not a retry to make it pass.

### F10 P3: the allocator fraction base may differ from the device total
- **Where:** `src/image_correction/resource_admission.py:221-228`.
- **Observed (reasoned):** the fraction is `budget / host-profile total`. PyTorch applies the fraction to the device's own total memory, so the bytes differ whenever the host-profile total (for example nvidia-smi MiB rounding) differs from the device's. That matters if the host total is under-stated.
- **Minimal fix:** a B3 obligation: compute the fraction from the device total, or refuse a mismatch at admission.

## Gemini's S4 findings

| Gemini finding | Status | Evidence |
|---|---|---|
| P1: symlinked `database_path` bypasses locality and the lock (`store_instance.py:80-84`) | **Refuted as P1 for the S4 call sites; P3 hardening remains** | Both stores pass a path resolved by `resolve_project_path` (`paths.py:85`, `Path.resolve(strict=False)` follows a final link) and checked to be inside the project root (`correction_jobs.py:583-606`, `generation_jobs.py:400-416`). After that, correction refuses a link at every connection (`correction_jobs.py:3516-3518`) and generation refuses a changed resolution (`generation_jobs.py:446-452`). An NFS target outside the root is refused there. If the root itself is on NFS, the parent check catches it. Residual: the public helper should resolve the full path itself; hardlink aliases are not covered by any resolve. Symlink probe `skipped` (WinError 1314, no privilege); reasoned. |
| P2 case A: `\\?\` stripped from long paths gives a false refusal | **Not reproduced here; P3 at most (fails closed)** | Probe: a prefixed path over 260 characters, stripped, still reports `local` on this host. If it failed, it would refuse (fail closed), not admit. Keeping the prefix works (drive type 3, probe). |
| P2 case B: `\\?\UNC/...` bypasses the UNC check | **Refuted for the reachable path** | `hold_store_instance` passes `os.fspath(<resolved Path>)`, and pathlib normalises `/` to `\`. Probe: `\\?\UNC/server/share/runs` becomes `\\?\UNC\server\share\runs`, which is refused. Only a direct call with a raw string differs, and the code has no such caller. |

## Evidence

- **Environment:** `.venv` Python 3.12.10. `image_correction` imported from the worktree `src`. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, scratch at `<worktree>/.tmp/r3-review/svcres/`. Every pytest ran through `test_slot.py`.
- **Changed tests, once:**
  - Command: `pytest -q -n 2 tests/unit/test_resource_admission.py tests/unit/test_service_dispatch.py tests/unit/test_service_signals.py tests/unit/test_store_instance.py`
  - Result: **265 passed, 1 skipped** (Windows replaced-file case).
- **Probes** (scratch copy `tests/unit/test_review_probes.py`, deleted): F1 (generation and correction), F2, F4, F3 (6 types), F5 and the Gemini P2 forms reproduced as described. The Gemini P1 symlink probe was skipped (no privilege).
- **Reviewer mutants** (scratch copies of `src`, focused file each):

| Mutant | Target | Result |
|---|---|---|
| R1 | `_release` keeps the `_HELD` entry | **survived** (F9) |
| R2 | `_usable_from` checks freshness at `now`, not at cooldown end | killed (`test_service_dispatch.py`) |
| R3 | a `time_shared` claim skips its own-fit check | killed (`test_resource_admission.py`) |

- **not_run:**
  - Ruff and mypy: author-run, no concrete suspicion (decision 111).
  - `--hypothesis-profile=explore`: F2 does not need it.
  - Linux flock and mountinfo paths: Ubuntu CI only.
  - Full suite: worktree rule.
  - GPU, network: out of scope.

## Coverage

| Dimension | Result |
|---|---|
| Byte units, per-worker `budget + reserve`, `admit_free`, `allocator_fraction` | Consistent in code; doc wording F7; device-total base F10 |
| Exclusive sole claimant; duplicate, empty or unsorted GPU ids; key equality; bool/float refusal | Clean |
| Mixed share modes | **F4** |
| Dispatch never picks cooling, saturated, fresh-draining or fresh-not-ready endpoints; stale or unknown only as a probe with nothing in flight (as the design says) | Clean |
| Deadline termination, `now < retry_at <= deadline`, no busy loop | Bounds clean; **F2** false give-up |
| Retry classes: paid never re-sent after ambiguous; job submission only to the same endpoint; `idempotent` only for pure compute | Clean; F6 design delta. The route-to-class table is S3, not yet checkable |
| `service-signals/1` types versus the design note | Capacity block clean (F3 fix correct); **F5** |
| S4 lock exclusive across processes (Windows tested; Linux CI) | Clean |
| Lock taken before recovery | Clean on the first start; **F1** on restart |
| Lock held for the lifetime, released on every exit path, no stale lock blocking restart | OS drop on kill tested; F8 failed-startup path; F9 test gap |
| Locality refusal | Windows clean (Gemini P2 refuted or minor); **F3** Linux |
| Stateful profiles cannot declare more replicas than their stores allow | Clean: `replication()` per kind, loader refuses omission, 41 profiles declare 1 |
| Decision 315 (no ceiling, no single-value Literal, omission refused) | Clean |
| Allowlist rows (`scaling`, `max_replicas` as validation gates; `store_interfaces` unreachable) | Honest |
| Hypothesis oracles independent | Independent of the code; the dispatch oracle shares the expiry-only model (F2) |
| Secrets, network, GPU | Not touched |

## Cleanup

The scratch tree `<worktree>/.tmp/r3-review/svcres/` (copy, mutants, probes, basetemps) was deleted after this report. No process is left running.
