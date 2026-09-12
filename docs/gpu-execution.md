# Single-GPU and Multi-GPU Execution Design

This is an implementation requirement, not a benchmark or a claim that distributed execution already exists. The current development and server profiles each use one GPU, while future deployments may expose multiple GPUs. Every offline/self-hosted VLM, segmentation, embedding and image-editing service must therefore scale to all explicitly selected compatible GPUs without source edits; current single-GPU evidence must not be presented as proof of that future topology.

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
