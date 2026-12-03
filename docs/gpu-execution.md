# Single-GPU and Multi-GPU Execution Design

## SAM support preview before plural generation

WP8 runs `fork`, `support-preview`, review of the frozen candidates/envelope, then `execute`. The preview phase owns only the configured managed SAM listener, closes the client, stops the listener and verifies resource return before proceeding. External SAM remains independently owned. Existing SAM topology, micro-batching, startup/inference/drain/cleanup and correction support deadline budgets are reused. Closing HTTP alone is not proof of VRAM release.

PM GPU smoke, from the canonical environment with the candidate source selected:

```powershell
.\.venv\Scripts\python.exe scripts/wp8_editor_comparison.py run-phase --project-root . --run-root runs/r2-editor-comparison/<new-run-id> --phase support-preview --confirm-live
```

Use a fresh freeze and refreshed single-route profiles declaring `correction.support_preview`. Record pinned SAM provenance, preview/mask/overlay/envelope hashes, unchanged child ETag, zero generation debits/editor calls, process exit and measured memory return. Repeat preview to verify idempotence. Verify timeout/partial response/cancellation/cap/policy/area/protected-overlap stops before generation. Additional composite dilation of an approved envelope currently refuses before debit. CPU doubles are separate evidence. In the implementation lane that added the preview, Windows GPU, H200/Linux GPU, quality and performance were `not_run`; the Windows GPU preview then ran live in `wp8-final-d` and `wp8-final-e` (26 rows each), while H200/Linux GPU, quality and performance remain `not_run`.

This is an implementation requirement, not a benchmark or a claim that distributed execution already exists. The current development and server profiles each use one GPU, while future deployments may expose multiple GPUs. Every offline/self-hosted VLM, segmentation, embedding and image-editing service must therefore scale to all explicitly selected compatible GPUs without source edits; current single-GPU evidence must not be presented as proof of that future topology.

## Step 1 of every GPU run: the CPU preflight (R3-GPU-PREFLIGHT, decision 337(2); R-254, R-255)

Before any model load, GPU lease or paid call, run the shared preflight. It needs no GPU and no network, loads no model and never opens a key file; it exits `2` before any GPU work when a row fails.

```powershell
.\.venv\Scripts\python.exe scripts/gpu_preflight.py --profile configs/preflight/<run-kind>.example.yaml --run <run-kind>
```

Rows (each failure names its reason): `profile` (loads, validates, `enabled: true`), `binding` (the profile names the same run kind, runtime profiles and outputs as the entry point, and the profile `gpu.gpu_ids` equal the GPUs the entry point really uses, which it reads from the managed local sections of those runtime profiles: `segmentation.resources.gpu_ids`, the managed-local editors' `resources.gpu_ids`, the VLM replica device groups (from `vision.resources.gpu_ids`; B3); a run kind that loads a local model refuses an empty `gpu_ids` on either side, so the lease and resident-process checks cannot be skipped; the standalone script below derives the run's GPUs from the profile's own runtime profiles, so for it this row confirms the profile is self-consistent, not what another script starts), `runtime_profile:<p>` (loads through the production loader, under `configs/`), `paths` (every managed path inside the project root), `artifacts:<group>` (pinned size, hash and manifest through the production verifiers), `precision` (the run script itself calls `initialize_owned_torch_precision`; a test fixture never counts), `outputs` (fresh, or the same run identity under the entry point's own explicit resume flag; an unreadable path is a failed row), `credentials` (file exists; content never read; a name is `[A-Za-z0-9][A-Za-z0-9_.:-]{0,191}`, so `editor_route:<id>` and `openai_images_route:<id>` can be required and any other name is refused at profile load), `gpu_lease` (zero-wait try-acquire, released at once; held means `gpu_lease_busy`; a `dedicated` service that acquires within the same instant can see one `gpu_lease_conflict` and must be restarted, inherent to try-acquire) and `gpu_processes` (read-only `nvidia-smi` queries; a compute process on a selected GPU fails closed unless its reported name is in `allowed_resident_processes`, an unreported name included, and the detail names the pid; a missing `nvidia-smi` is `not_checked`, or a failure when the profile sets `nvidia_smi: required`). A group that only some listed runtime profiles can check (the others are external services) is `not_checked`, labelled `partly checked`, never `pass`. Nothing is stopped, stolen or deleted.

Each entry point takes `--preflight-profile` (a missing, disabled or invalid profile is refused by name, never skipped) and runs the same checks before its first model load or paid call: `sam_count_dump`, `count_verifier_qualification`, `generation_batch_measure`, `qwen21_generation_smoke`, `qwen21_condition_size_compare` (GPU mode), `wp10_vlm_live_requalification`, `wp13_qwen_live`, `wp8_editor_comparison` (every live phase), `r3_e2e/run_generation_e2e` and `r3_e2e/generate_count_sets` (an image directory that already holds files is refused unless `--resume` is passed, and then its manifest must name the set). The profiles are `configs/preflight/<run-kind>.example.yaml` ([configs/README.md](../configs/README.md#gpu-preflight-profiles-r3-gpu-preflight)). `artifact_check: full` hashes every pinned file (the committed value; about 3 s for the 3.3 GB SAM snapshot on a warm cache, measured 2026-10-15); `size_and_manifest` skips the hash and labels the row `hash not verified`.

The `src/` smokes below are run through `python -m image_correction ...` and are not wired (R3-GPU-PREFLIGHT wires `scripts/` only). Run the nearest kind as step 1; it checks the profile, the artifact group, outputs, lease and residents, not that smoke's own arguments.

| Smoke | Step 1 `--run` |
| --- | --- |
| `sam3_smoke`, `sam3_parity` | `sam_count_dump` |
| `qwen_smoke`, `qwen-live-smoke` | `wp13_qwen_live` |
| `editor_smoke`, `editor_concurrency_smoke`, `flux2_smoke`, `flux2_reference_smoke`, `flux2_service_concurrency_smoke`, `editor-serve` | `qwen21_condition_size_compare` |
| `dino_smoke`, `embedding_live_smoke`, `b3_cluster_smoke`, `correction-serve` | none: no artifact group exists for them (`not_run`; lease and residents can be checked with any kind whose `gpu_ids` match) |
| `scripts/preservation_label_round.py` | none: CPU only, no model |

## Configuration, not source edits

Every GPU-capable entrypoint must accept automatic discovery and/or explicit device selection, requested GPU count, worker count, worker/model strategy, per-device capacity, batch limits and execution budgets through configuration or documented CLI overrides. Report effective selections.

Explicit GPU requests must fail clearly when devices or prerequisites are unavailable. Automatic mode can select CPU only for workloads with a documented CPU-capable path, within explicit limits. Do not fall back from a requested real GPU test to a mock while reporting success.

## Independent workloads: dynamic task queues

Use a shared dynamic queue for independent preprocessing, cache/embedding creation, segmentation across images and independent inference requests. A worker acquires the next compatible task when its resources are available rather than receiving a fixed data slice for the entire run.

Every active service must accept bounded concurrent submissions and prove non-sequential execution through compatible micro-batches, backend parallel slots or multiple workers. Merely accepting several requests into a queue and then executing every eligible item one-by-one is not compliant. On one GPU, batch compatible requests within a finite configured window; on multiple GPUs, assign independent batches dynamically. Keep cancellation/deadlines and result ownership per request.

Track task ID, run/source/reference hashes, stage dependencies, required capabilities, estimated memory, retry budget, output ownership and status. Bound queue size and apply backpressure. Restrict each worker to its configured devices. Track model residency and unload policy; device idleness alone does not imply enough free memory.

When a project-owned queue has no runnable or in-flight work, release its device lease and unload or stop the owning model worker/service. The same cleanup is mandatory on success, failure, timeout, cancellation and test teardown. Do not keep a warm model implicitly for latency. A warm pool is an explicit user-approved deployment profile with bounded per-service RAM/VRAM/CPU, maximum workers and idle timeout.

Use per-model/project caches with locking for downloads and atomic artifact writes. A worker failure must not produce a duplicate successful output. Retry only safe operations with explicit limits. A cloud timeout with unknown completion is not automatically safe to retry or bill again.

Load balance compatible tasks while keeping required data/model affinity when beneficial. Tasks blocked on parent stages are not runnable. Keep one scene's interacting people, object-reflection relationship or coordinated edit in the same logical request; a mask count is not a request-sharding rule.

The 8GB preset allows only one incompatible heavy-model service to own the GPU at a time, but the active service must still micro-batch or otherwise overlap compatible client work. A server can use multiple workers/devices without changing application source. Cloud editing uses its own rate/permission budget and is not a GPU worker simply because the application has GPUs.

## Sharing GPUs between independent services (R2 WP12-A1)

Services that run on one host coordinate their GPUs only through a host-local lease, never through each other's processes. Each managed GPU section (`segmentation`, each managed editor route, managed `vision` and a managed `knowledge.embedding` on CUDA) declares a required `gpu_sharing` block. It is `null` for CPU and external providers.

**The `gpu_sharing` block:**
- `mode: host_lease`: the service waits at most `lease_timeout_seconds` for its GPUs. The timeout must be below the service's own request or startup deadline. On timeout it reports busy: SAM, the editor and the VLM gateway return 429; embedding returns 503 `managed_embedding_backend_unavailable`. The embedding error body may add an optional `error.cause` (additive; decision 738): the backend's own refusal code, a fixed code matching `^[a-z][a-z0-9_]{0,63}$` (a value outside it is dropped), set by the worker as `gpu_lease_timeout` or `gpu_lease_failed` for a lease failure or a code of an `image_correction` exception. The embedding server answers `managed_embedding_timeout` with 504; the knowledge API (including its in-process embedding path) forwards the `cause`, else the service code, as its own 503 code (504 for a timeout) and logs one WARNING per hop.
- `mode: dedicated`: never waits, and `lease_timeout_seconds` must be `null`. It is allowed only in standalone service profiles and requires `host_service_set`. Another holder of the GPU is a configuration contradiction, reported as `GpuLeaseConflictError`. Every service maps it to the documented 503 `{"error":{"code":"gpu_lease_conflict"}}`, never a 500: SAM, the editor, the VLM gateway, the embedding service and the knowledge API's in-process embedding path. The request does not reach the model, and the worker slot is returned.
- `lease_directory` must be under `.tmp/`, for example `./.tmp/gpu-leases`. `host_service_set` names a `configs/hosts/*.yaml` file or is `null`.

**How a lease works:**
- A lease is one OS lock per CUDA index, on `gpu-<index>.lock`: `msvcrt.locking` on Windows and `fcntl.flock` on Linux.
- It is taken all-or-nothing, in ascending index order, when a model is about to become resident. It is released only after the owner has unloaded.
- Managed Qwen keeps direct and Time Shared warm-pool GPU leases through native process-tree teardown. On Windows, a separate custodian takes the byte-range locks, registers each Job before launch, and releases the locks only after verifying that every Job is empty. The supervisor's control-pipe EOF triggers that teardown after a crash. On Linux, each subreaper inherits the existing lease descriptors before starting its native child and retains them through the kernel's no-children proof.
- A failed unload keeps the lease until the process exits (fail closed: the GPU may still hold the model).
  - The embedding service then marks itself unhealthy instead of waiting on its own stranded lease. `/health` returns 503 `{"status":"unhealthy","reason":"gpu_lease_stranded"}`, and a new CUDA load is refused at once with 503. A failed backend close without a lease (for example on CPU) reports `reason: backend_cleanup_failed`, and requests get 503 `managed_embedding_cleanup_failed` (previously 400). Only a restart recovers. The `/health` reason code is public (PM decision approved, decision 159).
  - The knowledge API's in-process embedding path refuses new loads the same way, but its liveness endpoint does not yet report the stranded state (open item).
- An unexpected OS error from the lock call closes the lock-file descriptor before it propagates; a lease attempt never leaks a descriptor.
- The OS drops the lock when the holder exits or is killed, so a crash never strands a GPU. On Windows the release can lag slightly behind process exit; the bounded wait absorbs it.
- Lease files are created with mode `0600`. Every service that shares a lease directory must therefore run as the same OS user. When WP12-C runs the services in separate containers, each container must mount the same host directory at `<project_root>/.tmp/gpu-leases` and use the same user ID. A service that cannot open the shared lock file fails; it never falls back to a private directory.
- Each service reports its lease state in service-info (`gpu_lease`: mode, held IDs, waiting, acquired, timeouts, conflicts). See [N037](note/N037-wp12-service-boundary-libraries.md).

**Host service set:**
- `configs/hosts/*.yaml` lists the standalone GPU service profiles on one host.
- Before serving, every member loads the file and every member profile, and computes each member's GPU claims from its own settings:
  - SAM: `gpu_ids[:max_gpu_workers]`;
  - editor: the route's `gpu_ids[:max_gpu_workers]`;
  - VLM: the replica device groups;
  - embedding, DINO, OCR: the CUDA indices of their `resources` block, each charged `workers_per_gpu x (budget + reserve)`;
  - reranker, restorer (B4, decision 411): in-process members of the knowledge host's concept model pool, never serving processes. A host lists both or neither under the profiles the pool names; the pool checks the whole set when it starts (`validate_pool_host_members`) and a service that validates the set reads their claims from their own `resources` blocks. Each is charged `budget + reserve` as `time_shared` with an idle CUDA context (`reserve`) while the other holds the GPU. Their release proof is `allocator_zero_on_drain`: before the pool hands the host lease back (after the last member closes with no other load in flight, and after a failed, timed-out or cancelled load) it reads the CUDA allocator and keeps the lease unless it is an integer zero (a retry repeats the check; on demand the peer member is refused by name meanwhile). Peers resolve the members to the one lease label `concept-models`, which the pool publishes. The committed 8 GB host lists no pool member because DINO plus both members need 9 GiB of the 7.96 GiB board; the CPU tests prove the admission, the GPU run is `not_run`.
- It fails closed in any of these cases:
  - a GPU claimed by a `dedicated` member is claimed by another member;
  - a member uses a GPU the file does not declare, or the members' charges exceed a GPU total (`host-resources/1`, configs README);
  - the serving process is not a member;
  - a member uses another lease directory or host set.
- The check compares configured CUDA indices, so every service on the host must see the same device numbering. Do not remap devices per service with `CUDA_VISIBLE_DEVICES`.

**Budgeted co-residency (`gpu-lease/3`, B2; R-254, decisions 364, 366):**
- `resources.share: budgeted` (DINO, OCR) lets members hold one GPU together while their budgets fit. The lease directory gains `ledger.json` (protocol `gpu-lease/3`, at most 1 MiB), its mutex `ledger.lock`, and one `holder-<token>.lock` per live entry. Budgeted holders take `gpu-<i>.lock` shared; `host_lease` and `dedicated` holders take it exclusive, so whole-GPU phases and the budgeted group never overlap.
- Admission runs under `ledger.lock`: the entry fits when the live needs on each GPU plus the new need stay within the GPU's capacity (the host total minus what non-budgeted members keep resident while idle). A ledger whose total or capacity differs from the service's host profile is refused. A full GPU waits up to `lease_timeout_seconds`. Exclusive waiters (`host_lease`, `dedicated`) get no priority over the budgeted group: a steady stream of budgeted admissions can keep one waiting until `lease_timeout_seconds` expires and it reports busy.
- Liveness is the holder lock, never a PID probe (U4): an entry whose holder lock can be taken belongs to a dead process and is pruned at the next admission. Release writes nothing; the OS drops the lock with the handle. Windows may release a killed process's lock late ("depending on available system resources"), so a dead entry can block until the OS drops it. A dead entry's holder file is deleted only after the pruned ledger is on disk, so a refused or interrupted write is retried at the next poll and never leaves an entry without its file (that state refuses every admission until an operator stops the members and removes the ledger). For that recovery, `gpu_ledger.snapshot_ledger(lease_directory)` is the operator's view of the pruned ledger: it takes the mutex (returns `None` while another process holds it), prunes dead entries, writes the pruned ledger and deletes their holder files, so it is not read-only; it raises `LedgerError` when an entry has no holder file, and that state needs an operator to stop every member of the lease directory and remove the ledger. No service endpoint exposes it yet.
- Locality: the lease, ledger and store-instance lock directories must sit on a local filesystem (Linux: `btrfs`, `ext2/3/4`, `f2fs`, `overlay`, `tmpfs`, `xfs`, `zfs`; Windows: removable, fixed or RAM drive, no UNC path). A network or cluster filesystem is refused on every platform, because its locks may not exclude.
- Enforcement: each worker still applies its own cap (allocator fraction) and refuses a device whose real total is below the host profile's declared total. The OCR front re-decides each CUDA worker's report with the shared `allocator_fraction`/`admit_free` rule (F-S4).
- Evidence: CPU and real multi-process tests on Windows (`test_gpu_ledger.py`, `test_local_filesystem.py`, `test_host_service_set_b2.py`, `test_ocr_device_admission.py`). The Linux `flock` rows run in Ubuntu CI and are `not_run` locally; no GPU run.

**Concurrency is unchanged by leasing:**
- Distinct GPUs run in parallel.
- Services that share a GPU serialize only while a model is resident, and each keeps its own bounded admission, micro-batching and deadline.
- CPU tests show overlap on distinct GPUs, parallel SAM and editor slots, and two in-flight VLM gateway requests while a third gets 429. They also show serialization on one shared GPU. They do not show real multi-GPU execution.

## Warm pool (R3 POLICY, decision 320; R-257)

Residency stays `unload_when_idle` everywhere unless a profile carries a user-approved `warm_pool` block. Every committed profile declares `resource_residency: unload_when_idle`, `idle_grace_seconds: 0`, `allow_warm_pool: false` and `warm_pool: null` (the keys are required; a missing key is refused). A pool is an explicit block: `approval_decision`, `profile_label`, `max_resident_workers`, RAM, VRAM and CPU-thread budgets, `shared_gpu_residency` (`refuse | allow`) and `contention_poll_seconds`. No source ceiling applies to any of them.

| Consumer | Where | Resident unit | Proof of release |
|---|---|---|---|
| SAM 3 service | `segmentation` | the worker child | child exit, then lease release |
| SDXL local editor | `editor.local` (SDXL only; other editors refuse a pool) | the persistent editor child | child exit, then lease release |
| Execution pool | `execution` plus `vision.warm_footprint` | one managed Qwen replica (`qwen-replica-<i>`) in a `ResourceManager` | replica stop, then lease release |

- A worker stays resident only after a fully validated batch whose measured residency report fits the budgets; any error, timeout, cancellation, missing report or in-process adapter unloads at once. `torch.cuda.empty_cache` is never proof of release.
- The execution pool owns the one host lease (label `execution`) while any replica is loaded; the replicas take no lease of their own. `vision.warm_footprint` (`ram_bytes`, `vram_bytes`, `cpu_threads`) is the per-replica footprint, declared per deployment because no measurement exists for a child llama.cpp process (PM decision pending user review). Load refuses: a pool without a `managed_local` vision profile or without a footprint, a footprint without a pool, a footprint above the pool budgets, VRAM set on only one side, and `execution.gpu_sharing` different from the lease that `vision.resources.share` and `vision.gpu_lease` describe. Since B3 `vision.resources.lifecycle.unload` is `warm` exactly when `execution.allow_warm_pool`, and its `idle_timeout_seconds` equals `execution.idle_grace_seconds`. `QwenSupervisorPool.stop` closes the manager, which stops every warm replica, cancels its idle timer, releases the host lease and retracts `protocol-execution`.
- Stop budget: every pooled stop (drain, idle, contention, close, failed-start cleanup) uses `vision.shutdown_timeout_seconds` per terminate and kill phase, never a request's `shutdown_deadline`, because it may run after the request ends. The key is required in every vision block. A stop that still fails leaves the replica `stop_failed` and keeps the host lease, because the unreaped process may still hold VRAM. The next lease or `close` retries the reap and releases the lease once it succeeds; otherwise the lease or close fails with a clear error.
- Starts and stops run outside the manager lock (`starting`/`stopping` states). A warm replica stays leasable while another replica starts. Each caller passes its own start arguments; a caller that waits for another caller's transition on the same replica is bounded by its own deadline and cancel signal (polled every `vision.readiness_poll_interval_seconds`). The host-lease wait is bounded by the caller's deadline and the lease timeout.
- Shared GPU (`shared_gpu_residency: allow`, needs `gpu_sharing.mode: host_lease` with a `host_service_set`, and `contention_poll_seconds` + teardown below the lease timeout): lease protocol `gpu-lease/4` (AUD-028/029). A waiter announces itself with an OS-locked marker `gpu-<i>.want-<label>-<pid>`. The marker is created, locked, then checked to still be the file its name reaches, with up to `_MARKER_ATTEMPTS` retries, the same sequence on Windows and Linux, so a holder probing for stale markers can never unlink a live waiter's marker. A service declares `protocol-v4-<label>.<token>` and holds its OS lock for as long as it serves: embedding and knowledge publish in their ASGI lifespan (compositions are inert), the concept lender and Qwen at start or first lease, SAM and the editor before serving; each retracts on drain, stop, cancellation or failed startup, and only the same file it created, so an old publisher cannot retract a replacement. A declaration counts only while its lock is held; a torn (empty or partial) one is removed only when its lock is free. Peers come from the validated profile and overlapping GPUs. A holder stays warm only while every other overlapping member has a live v4 declaration and no peer waits; a waiting peer makes it stop, then release the lease. Labels: `sam3`, `editor`, `vlm`, `embedding`, `execution`, `concept-models`.
- Rollout (PM decision pending user review): mixed versions are refused, never mixed. A legacy `gpu-lease/2` declaration from an overlapping participant, or an unreadable one, gives `warm_refused_legacy_declaration` (cold admission unchanged), so upgrade every warm participant on a host together; remove a legacy file only after verifying its service has stopped.
- The SAM and editor idle monitors run as daemon threads (close still joins them). A due entry whose slot is still owned by a finishing batch is retried after a short bounded pause (`_EVICT_RETRY_SECONDS`), not spun on; if the service is unhealthy the slot never returns, so the monitor unloads it itself (eviction reason `stranded`) and the lease is released.
- SAM and editor warm admission (AUD-017): the residency report and peer observation are gathered outside the lock; the final aggregate CPU/RAM/VRAM/count check and the reservation happen together under the lifecycle lock, so two finishing slots cannot both pass one stale snapshot. A resident being evicted keeps counting until its unload and lease release are proven.
- Request ownership (AUD-015, AUD-018; PM decision pending user review, 821): a cancelled or timed-out request keeps its admission slot until the offloaded work (OCR/embedding image decode, SAM segment, generation preparation) actually exits, so a client retrying right after a 504 can briefly get a 429. The VLM gateway carries one absolute deadline from admission through the forwarded POST and closes the stream and client before the lease and slot are returned. Native socket close behaviour is `unmeasured`.
- Evidence: CPU tests with labelled doubles (`test_v1g6_ownership.py`, `test_warm_resources*.py`, `test_sam3_warm_pool.py`, `test_editor_warm_pool.py`, `test_qwen_warm_pool.py`, `test_gpu_lease_protocol.py`). The live GPU warm run, `gpu-lease/4` across real processes and the Linux flock race are `not_run`.

## Cold start and scale-to-zero (R3-SERVICE-RESOURCES S6, decisions 371, 418)

- **What is measured.** Each managed service publishes the wall time of its first admitted request of a cold period (the opener; 2xx; a counted model load in between) as `cold_start_seconds_last`, with `signals.cold_start` in the keyed `/v1/service-info` (wire: [contracts/README.md](../contracts/README.md)). A service that cannot count its own loads, including the attached VLM gateway, reads `null`; nothing is estimated.
- **Harness.** `python -m image_correction.cold_start_harness` starts one managed service from its profile (owned process; spawn, readiness, first-request and kill deadlines come from the profile's own deadlines or required flags, none from source), sends a synthetic probe from `tests/fixtures/cold_start_probes/` bound by SHA-256, reads the service's own figure, drains it through `POST /v1/drain` and checks the exit status, the process tree and (when `nvidia-smi` is present) that GPU memory returned. It writes one record per cycle under `runs/`, never a mean or percentile, and needs `--confirm-live`. Only exit status 0 is a release. An attached gateway counts no cold start of its own (zero counted, figure `null`), so the harness still drains it through the keyed route, never kills it, and reads its exit 5 (`stopped_resident`: it stopped, its resident backend released nothing) as cycle status `stopped_resident`, never as a release or a cold-start sample of the backend; a managed service that counted none and exits 0 ends `measurement_missing`. A request or drain timeout of either HTTP library (`httpx`, `httpx2`) reads `request_timeout` or `drain_timeout`. An unexpected error or an interrupt (exit status 130) still writes the cycles finished so far, marked `interrupted` for an interrupt; each cycle closes its ownership handles.
- **Scale-to-zero is the user's choice (decision 418).** `scaling.workload_class` (`latency_gated|batch`), `scaling.min_replicas` and `scaling.idle_period_seconds` are required profile values (committed: `latency_gated`, 1, 300; [configs/README.md](../configs/README.md) says how to pick). `min_replicas` counts running service processes, not resident weights: a model still loads on demand and unloads when the queue drains, so a scaled-to-zero process pays a model load on its first request, and a warm model needs a `warm_pool` profile (above). The correction process publishes `service_demand_waiting{service}` for the orchestrator that starts a stopped service, labelled with the target's own `service` label (`sam3-segmentation`, `qwen-vlm-gateway`, `managed-embedding`, `dino`, `local-editor`); this project ships no such orchestrator.
- **Evidence status.** The recorder, harness, probes, keys and gauge have CPU tests with labelled doubles (`test_service_cold_start*.py`, `test_cold_start_*.py`, `test_scaling_scale_to_zero_choice.py`, `test_service_demand.py`). Live cold-start and scale-to-zero runs on the 8 GB profile and on the H200 are `not_run` until a GPU round runs the harness on that hardware; the committed 300 s idle period is unmeasured.

## Model parallelism versus task parallelism

Replicating a model on multiple workers increases independent-task throughput but does not make one oversized model fit. For large-model inference, use only a sharding/tensor/pipeline-parallel or offload mechanism supported by the actual backend; otherwise report a capability/resource limit. Do not claim arbitrary GGUF or external-server engines support a distribution mode without checking.

Single-request latency and batch throughput are separate measurements. Dynamic scheduling is not a promise that one edit becomes faster with more GPUs.

## Training, only when assigned

This project currently specifies inference, not mandatory training. Do not introduce a trainer to satisfy a generic rule.

When future work includes training, support a single-device path and DDP and/or FSDP as appropriate. For a model or optimizer state too large for one GPU, use DeepSpeed or a verified equivalent sharding strategy. DDP by itself replicates the model and is not the solution to that memory issue. Validate interactions between sharding, precision, accumulation, checkpointing and backend support.

Provide small configurable smoke runs and checkpoint/restart checks. CPU smoke training, when feasible, should use tiny synthetic data and a bounded number of real optimization steps, clearly labeled as a control-flow test rather than target-model training.

## Test and report requirements

CPU unit tests must cover queue fairness/dispatch, dependency ordering, one-worker operation, simulated multiple workers, failure propagation, backpressure, ownership and exactly-once artifact promotion. Simulated workers are not evidence of multi-GPU inference.

GPU smoke scripts must accept explicit one/multiple device configurations, use real adapters/checkpoints when live, emit output artifacts and environment/memory/timing metadata, and mark unsupported or missing prerequisites clearly. Multi-GPU inference should verify that tasks actually executed on the reported devices. For training in scope, verify distributed synchronization and resumption with bounded real GPU runs.

See [script deliverables](../scripts/README.md) and [test plan](../tests/CPU_GPU_TEST_PLAN.md).

## R2 D5 Linux editor lifecycle candidate

Managed editor compute and FLUX/Qwen HTTP trees use an isolated subreaper guardian
on Linux. Caller death closes a private socket and starts bounded cleanup; orphaned
and session-escaping children are adopted, terminated and reaped until kernel
`ECHILD`. Missing prerequisites or proof fail closed. Windows retains its Job
object path. Worker startup/shutdown/kill fields and HTTP startup/total teardown
fields supply the budgets; no cgroup path or new mechanism selector is required.
This candidate changes evidence hashes and requires fresh qualifications after
review. Linux CPU process tests and GPU live validation are `not_run` locally;
Windows mock contracts do not certify them. On Linux the guardian also inherits the
service's host GPU lease descriptors, so a restart that races a still-reaping
guardian fails closed (`GpuLeaseConflictError` or the bounded `GpuLeaseTimeoutError`)
until the guardian has proven the tree reaped and exited; this applies to services
with a `gpu_sharing` profile only. Under a FLUX/Qwen HTTP runner, the runner's own
guardian is a lease custody root: each compute guardian deposits duplicates of its
lease with it before launching compute and withdraws them only after its own
ECHILD, so the exclusion survives even when the outer cleanup kills the compute
guardian. On Linux the lease directory must be on a local filesystem; known network
or cluster filesystems (NFS, CIFS/SMB, Ceph, GlusterFS, Lustre, sshfs and others)
are refused at startup. See [N050](note/N050-linux-editor-subreaper-ownership.md).


## D5 Attempt 2 lifecycle boundary

Failed launches retain ownership and cannot restore adapter health without done/reaped proof and guardian exit zero. Initial TERM/KILL escalation uses the configured absolute cleanup window. After unverified reporting the guardian stays alive and continues SIGKILL/adoption/reaping until ECHILD. Linux live execution remains not_run locally. Other Linux paths still use process groups: base FLUX qualification (`flux2_smoke`), `editor_smoke`, `sam3_process` and Qwen acquisition (`qwen21_acquisition`). D5 does not claim containment proof for those paths.

## OCR worker lifecycle (R3-OCR-READERS)

The OCR front starts one reader worker subprocess per slot. The host GPU lease is taken before any child starts and released only after every child is reaped; a child that cannot be reaped strands the lease (state `stranded`, `/health` 503, new work refused with `cleanup_failed`). Release proof is process exit; a worker killed inside a batch has no allocator figure and is not a cleanup failure once its exit is proven. A lost slot is replaced; when none can be restored the supervisor gives up (state `failed`, lease released, requests refused with `reader_failed`) instead of holding the lease. Ownership survives a hard-killed front: Windows Job object with kill-on-close, Linux `prctl(PR_SET_PDEATHSIG, SIGKILL)` with a parent-pid check. CUDA profiles are `time_shared` only. Linux execution of the parent-death path is `not_run`. Details: [R3-ocr-readers](note/R3-ocr-readers.md).

## Project child processes run their parent's code (R3, 2026-10-14)

Every project-Python child (SAM and editor workers, the FLUX/Qwen HTTP qualification children, the Qwen-Image acquisition child, owned-service diagnostics, the Linux ownership guardian, WP8 live and B3 cluster children, the editor listener of `scripts/r3_e2e/generate_count_sets.py`) gets `process_origin.child_origin_environment()`: `PYTHONPATH` and `IMAGE_CORRECTION_PARENT_PACKAGE_ROOT` both name the directory the parent imported `image_correction` from. A dedicated child entry point refuses another origin (`setup_required`, or exit status 2 with one `process_origin_refused:` line on stderr). `python -m image_correction` checks only when a project parent named its root. Without this, a parent run from a worktree spawned children that imported the venv's editable checkout instead (the R3 SAM count run failed every request this way). `tests/unit/test_process_origin.py` guards the sweep over `src` and `scripts`: a new `-m image_correction...` launcher or child fails it until it is pinned. Remote `vast_host` code runs in the remote checkout and is outside this rule.

## Deadline accounting in the shared scheduler (R2 R-F1, 2026-10-02)

`ConcurrentBatchScheduler` counts a queued request that expires before execution in `rejected` exactly once, whichever thread observes the expiry first: the timed-out caller, the batch worker, or another caller's `submit`. Callers cancel under the scheduler lock, and a future is claimed atomically before its expiry exception is set, so a racing cancel cannot raise `InvalidStateError`. Two cases are not deadline rejections and are not counted: a request that already started running when its caller timed out (that request continues, and its admission is released once, when it completes), and a queued request that `close()` cancelled. The SDXL service qualification therefore requires `scheduler_rejected` 1 and refuses older reports that recorded 0. Every live qualification failure record now carries a fixed `failed_check` code that names the failing predicate.

## WP8 matched evaluation run

WP8 uses owned services, bounded resource admission, a debited generation ledger and a step watchdog for matched route evaluation. Use the [operator run sequence](../tests/CPU_GPU_TEST_PLAN.md#wp8-editor-comparison-operator-run), [architecture](architecture.md#wp8-matched-editor-evaluation-harness-r2-p7) and [strict example profile](../configs/evaluation/wp8.example.yaml). Every CLI live phase (`plan`, `fork`, `support-preview`, `execute`, `candidate-review`) ran live on Windows in `wp8-final-e`, with teardown receipts in its run root; the Qwen-Image execute stopped at `resource_release_unverified`. The reduced rerun `wp8-final-q` repeated the live phases for SDXL and Qwen-Image-2.1 (FLUX is unused there by design); its release check stayed clean, and two Qwen rows timed out at the 300 s support deadline (corrected root cause; the fix is on the unmerged R3 branch `r3-deadline-20261006`). Windows CPU doubles and Linux static typing do not establish GPU or Linux live behavior. Resource/quality budgets in the example remain proposals, not measured SLAs. Do not reuse stale qualification, enable placement continuation, or credit reference-plus-width dilation as supported.

**Heavy-model residency cap (decision 636, R-261).** `resources.max_resident_heavy_models` (required, at least 1, no source ceiling; example 1) bounds how many heavy models the harness's owned services can hold at once. `wp8_residency` reads the frozen, hash-checked runtime profile of every owned spec and counts units: one per selected GPU for the managed-local editor listener and SAM 3, one per replica device group for the Qwen replicas that correction-serve owns, and `worker_count` lease-free units for a CPU device. External endpoints and `share: budgeted` members count nothing. A CUDA section without a lease or GPU, or with more than one worker per GPU, refuses as unclassifiable. Inside one owned session and one lease domain (the root-contained resolved lease directory, case-normalised), units whose GPU sets intersect can never be resident together, so that session's bound is the exact maximum set packing: editor, SAM 3 and vision time-shared on GPU 0 under one directory count 1. Different domains are summed, so two lease directories on one GPU count twice (a conservative residual). Sessions are summed too (PM D6). An unverified residue's lease custody is unproven, and a nested session on its outer session's GPU would wait on its own process's lease, so either one blocks a further session at cap 1. The freeze (`validate_route_profile`) refuses a route whose plan, support-preview, execute or candidate-review services exceed the cap. At run time each heavy session atomically reserves its specs' units in one process-wide registry; at the cap it stops with `residency_cap_exceeded` before any debit (an execute row closes `not_run`), never waiting or evicting. A launched spec's units are released only by a verified tree-and-port stop; an unverified stop keeps them counted. The scope is one harness process: residue across processes or crashes is the host GPU lease's and the GPU preflight's job. The preflight binds the GPUs of those same route-owned units.

## Generation job scheduling (R3)

Local generation stages share `admission.max_concurrent_heavy_stages` through a non-pre-emptive priority gate (enhancement before generation, then arrival order) in front of the host GPU lease; the hosted Gemini generation stage skips the local heavy slot. The enhancement window is a static, load-validated budget. Live GPU timing is `not_run`. Details: [generation-pipeline.md](generation-pipeline.md).
