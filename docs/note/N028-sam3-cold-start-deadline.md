# N028 SAM 3 first-request timeout: cold library import, not model loading

Status: diagnosed on 2026-09-24; option A implemented in R2 WP5 on 2026-09-25 (Windows 11, RTX 5070 Laptop 8 GB, NVMe SSD, Python 3.12 project `.venv`, torch 2.14.0+cu130, Transformers 5.17.0). Root cause located to a phase; the OS-level mechanism inside that phase is inferred, not proven. Owner: Claude (user-delegated).

## Question and purpose

During the first durable-service E2E run, the first `POST /v1/segment` returned 504 after exactly the configured `segmentation.request_deadline_seconds: 120`. Later requests took 12-29 s. The user asked whether backend model loading causes this and to record the finding for other agents and developers.

## Evidence

- Failing worker `runs/sam3-worker-logs/worker-0433c8a3…log` (ignored): created 19:57:19.733, last write 19:59:04.465. Its only content is a Transformers deprecation warning and the `Loading weights 1468/1468` progress bar, which itself reports about 2.5 s. So roughly 100 s elapsed before weight loading began, and the remaining 15 s could not cover device transfer and inference before the deadline.
- A fresh `sam3-serve` later the same day served its first request in 12.5 s and the second in 11.5 s (workers spent about 8 s from spawn to loaded weights).
- Warm measurements in the project `.venv`: `import torch` 1.5-1.7 s, `torch.cuda.init()` 0.6-0.7 s, `import transformers` plus `Sam3Model` 3.1-3.2 s.
- Storage is an NVMe SSD; the SAM snapshot is 3.2 GB and `torch/lib` holds 2.8 GB of CUDA libraries. The worker `PYTHONPYCACHEPREFIX` cache (`.cache/sam3/pycache`) already existed since 2026-09-13, so first-time bytecode compilation is excluded. Windows Defender real-time and on-access protection are enabled (read-only status query; not changed).

## Findings

1. The project's model-loading code is not the bottleneck: `from_pretrained` of the pinned snapshot took about 2.5 s even in the failing run.
2. The delay is in starting a fresh worker process: interpreter start plus importing torch/CUDA/Transformers, which normally takes about 5-6 s. The most likely cause of the 100 s case is a cold OS file cache for about 6 GB of DLLs/weights after a long idle period plus on-access antivirus scanning of those files. This could not be reproduced on demand because flushing the OS standby cache needs administrator tools; treat it as a likely explanation, not a measured one.
3. The design makes this visible: `resource_residency: unload_when_idle` with `idle_grace_seconds: 0` starts a new worker for each drained queue (required by the project lifecycle rules), and `request_deadline_seconds` covers spawn, import, load and inference with no separate startup budget.

## Decision impact and guidance for other agents/developers

- Do not blame SAM 3 weights or the loader for a first-request 504 on Windows; check the worker log creation time against the `Loading weights` completion time first.
- Do not claim NVMe/disk read speed or first-time bytecode compilation as the cause (both excluded above).
- Options for a user decision, none implemented yet: a separately configured worker startup deadline in addition to the inference deadline; an explicit, user-approved warm-up or bounded warm pool; a larger `request_deadline_seconds` on the 8 GB development profile; or an antivirus exclusion for the project `.venv` and `models/` made by the user (agents must not change security settings).

## User decision (2026-09-24)

Option A is selected: a separately configured worker startup deadline (`segmentation.worker_startup_timeout_seconds`) in addition to the inference deadline, with a worker `ready` frame, a distinct `startup_timed_out` result and client/support timeouts that cover startup plus inference. Design and tests are WP5 of the [R2 task](../../tasks/archive/closed-20261231/R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md).

## Implementation (R2 WP5, 2026-09-25)

Option A is implemented for SAM and for every managed editor route ([task record](../../tasks/archive/closed-20261231/R2_WP5_STARTUP_DEADLINES_TASK.md)). The worker sends `ready` after import, load and device placement. The parent bounds spawn-to-ready by `worker_startup_timeout_seconds` (180 s on the development profiles) and ready-to-result by the request deadline, and reports `startup_timed_out` separately. CPU tests cover both timeout paths, a caller deadline during startup, a result without readiness and child teardown. The WP5 live SAM smoke recorded 8.3-9.5 s startup and 1.5-2.7 s inference per generation on a warm machine, so the cold 100 s case itself was not reproduced.

## Validation still required

A controlled cold-cache reproduction (for example after reboot, measuring per-phase timestamps written by the worker) and the same check on Linux, where no such delay has been observed or tested.
