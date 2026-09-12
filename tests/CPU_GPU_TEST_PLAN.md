# CPU-Bounded Testing and GPU Smoke Plan

## Default test environment

The coding agent runs implementation/tests in an isolated project virtualenv and assumes CPU-only hardware unless explicitly detected and authorized otherwise. Default tests must be small, deterministic where appropriate, timeout-bounded and independent of paid services or large downloads.

Tests must exercise implemented behavior, not just imports. A test double may simulate transport, masks or device availability for logic tests, but must be named and reported as such. Never use a fixture image as a purported live editor result.

## CPU suite

Cover configuration precedence/validation, model-path defaults/overrides and project-local cache controls, source normalization and hashes, schemas and dependency cycles, policy gates, target IDs, normalized-to-pixel conversion, mask composition and protection conflicts, source/reference order, response parsing, no-op, missing outputs, bounded retries, timeout uncertainty, replay invalidation and artifact ownership.

Exercise dynamic scheduling with one and multiple simulated workers, heterogeneous task duration, dependency blocking, failure recovery, safe retries and unique artifact promotion. These tests verify the scheduler implementation, not GPU kernels or multi-GPU model correctness.

Use tiny images and in-memory fake model outputs for mask logic. Keep network off and use temporary directories within the test workspace. Verify that no test writes model data into the home-directory cache or installs packages outside the virtualenv.

## GPU smoke suite to provide

A simple documented script must accept model/config paths, output directory, GPU IDs/count or supported auto-discovery, worker limits, precision, sample count and time budget. It must support one GPU and multiple GPUs without code changes.

Sprint 2 delivers `qwen-live-smoke` and `qwen-audit-smoke`; Sprint 3 adds `qwen-concurrency-smoke`, `sam3-live-smoke` and the standalone `sam3_parity` module. Sprint 4 adds `editor-bootstrap`, `editor-live-smoke`, a separate SDXL service-concurrency harness, the Qwen-first C01-C14 evaluator and an application-injected Gemini qualification harness. The SAM smoke covers text/box/combined/no-detection/multiple/occluded inputs, true batch-size-two admission, continuous parent/child/board sampling and transient child exit/reaping. Parity compares cached and uncached mask output at binary IoU 0.999 or better.

The bounded Windows SAM gate has run on generated non-private fixtures and records original-size masks, no-detection, multiple candidates and transient-process cleanup. The Windows SDXL gate records empty/full/partial masks, source-canvas output, direct batch behavior, two independent service submissions coalesced into one micro-batch, raw candidates and transient process/GPU teardown. It does not establish naturalness or pixel-exact preservation. Repeat each live gate on every target accelerator/OS before making a deployment claim. Record actual devices, model/runtime revisions, effective configuration, source/region/result artifacts and peak parent/child/board memory separately.

A multi-GPU run should dispatch independent samples through the dynamic queue and verify which devices did actual work. If only one GPU exists, record the multi-GPU live test as not_run; do not silently pass a one-device run under a multi-GPU label.

## Cloud smoke suite

Gemini live tests require explicit permission, credentials and a bounded cumulative call budget. Use only a reviewed subset of two to six calls; two independent overlapping calls are sufficient for concurrency evidence, and an instruction-only/soft-guide A/B pair can reuse those same calls. Save raw candidates and compare requirements/preservation without hidden paste-back. A network timeout is not a reason for an unconditional retry. Cloud tests do not prove local editor correctness.

## Training smoke, if training is assigned later

Write a tiny bounded CPU training smoke using the actual training control flow with synthetic data and a tiny test model where feasible. State clearly that it is not a target-model quality test. GPU smoke must cover configured single-device and distributed training, synchronization, checkpointing and restart under a verified DDP/FSDP/DeepSpeed or equivalent strategy. Do not invent a trainer in the current inference scope.

## Evidence categories

Report unit, mock/contract, replay, CPU live, GPU live, cloud live, human-reviewed quality and server performance separately. Mark unavailable prerequisites as not_run/blocked and provide a reproducer for the user's GPU environment. Compilation is not inference. A passing mock is not an acceptable substitute for a required live gate.

Run the CPU contract suite on both Windows and Linux. Run native/live evidence separately for each operating system and accelerator. The current Windows/RTX 5070 Qwen result does not certify the Linux/H200 source build or deployment behavior.
