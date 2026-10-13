# CPU Agent, 8GB Development Machine, and H200

## Distinct environments

The coding agent's default test environment is CPU-only unless hardware is actually detected and authorized. The confirmed development/integration machine is Windows 11 with 32 GB RAM and one RTX 5070 with 8 GB VRAM. The current deployment target is one H200 GPU. Do not replace one constraint with another or claim access to hardware that is not present.

The agent can implement complete adapters and run lightweight tests on CPU. Live SAM/editor/quality checks may require a user-run GPU smoke script. Missing hardware must be reported, not hidden by labeling mocks as live success. A CPU-only workspace does not authorize abandoning required local/GPU implementations.

## Isolated environment and test limits

Use the project virtualenv for every test. Default test commands use tiny fixtures, bounded steps/threads/timeouts and no paid API calls or large model downloads. Heavy CPU model inference is not automatically acceptable just because CUDA is unavailable. Provide opt-in live commands and document their resource needs.

## Tested Qwen development profile

The Windows profile uses two llama.cpp parallel slots, all 25 Qwen3.5-2B layers and the F16 projector on `CUDA0`, exactly 1,024 image tokens, 28,672 context tokens (14,336 per slot, raised from 16,384 so an 8,192-token output limit plus the stage images fits; R3-TOKEN-CONFIG) and server-level reasoning disabled. The VRAM figures in this paragraph were measured at the former 16,384 context and are stale for 28,672; they are re-measured in the GPU round (`not_run`). The Sprint 2 two-image smoke sampled about 2,328 MiB total board VRAM and 1.81 GB process working set. The Sprint 3 concurrency gate kept two request leases active with 4.659 seconds overlap and about 2,190 MiB sampled board use. The server stopped after the final lease and observed board use returned to 0 MiB.

An earlier run with automatic reasoning/template behavior failed inside CUDA during image processing. Partial/full GPU offload tests showed that 2B capacity itself was not the cause; full GPU operation passed after `--reasoning off --reasoning-budget 0`. Keep this regression gate when changing the model, projector, llama.cpp, CUDA or prompt ordering. CPU projector remains a slower fallback.

## Tested SAM development profile

Stop Qwen before loading SAM on the shared 8 GB GPU. The tested SAM profile uses BF16, documented 1008-pixel preprocessing, batch size two and one transient compute child. The final generated-fixture gate measured 3,768,426,496 bytes peak child RSS and 2,994 MiB peak board VRAM. Every batch child exited and was reaped; after close the lightweight parent was about 61 MB and board use returned to 0 MiB. A persistent parent never imports Torch/Transformers.

## Gemini development profile

Gemini editing remains cloud-gated and does not justify keeping local GPU services resident. The minimum two-logical-call A/B run reached the provider concurrently but returned no image candidates. No further application call occurred, while N009 shows that SDK-internal retry attempts were not observed; no Gemini capability was minted. If a later measured profile requires local Qwen at the same time, Qwen can move the projector or model layers to CPU, but that is an explicit fallback rather than silent adaptation.

## Fully local development profile

The upstream generator releases its GPU allocation. Qwen uses CPU or releases/offloads its GPU allocation. SAM runs in an owned worker, then releases memory. Only then start/use the local editor under a compatible residency policy. Release its allocations before GPU verification when necessary.

The tested SDXL FP16 editor reached 7,254 MiB of the reported 8,151 MiB board memory and returned to zero after each transient child. It formed one real two-request service micro-batch, but its raw candidates visibly changed the face and therefore do not establish naturalness or pixel-exact preservation. On this 8 GB profile, do not overlap SDXL residency with Qwen or SAM.

A semaphore or queue alone does not prove concurrent execution or unload resident weights. Clearing a Python CUDA cache cannot free a different service process's allocations. Project-managed services require explicit lifecycle/placement controls; external services must report their own capabilities without the client claiming remote teardown. Stop only application-owned processes and never kill unrelated system processes.

The default residency policy is load/start on demand and unload/stop when the owned queue has no runnable or in-flight task. Apply cleanup after successful completion, failure, timeout, cancellation and development tests. Release model references, CPU workers, pinned/shared memory, file handles and GPU leases using supported backend lifecycles. Agents must stop every development service or subprocess they start before handoff. Keeping a model warm requires a separately approved profile with explicit RAM/VRAM/CPU budgets and an idle timeout.

## Memory and scheduling

Account for weights, activations, vision caches, text encoders, VAE, runtime buffers, display use and other processes. Autocast does not prove all stored parameters have changed dtype. `device_map="auto"` is not evidence that a task fits 8GB.

Choose explicit configurable placement and precision; record effective settings and real memory measurements. Do not silently lower resolution or switch models after OOM. Custom resolution is an experimental profile with quality regression tests. CPU fallback must be explicit and bounded.

The general scheduler supports a configurable one-worker profile on the 8GB machine and requires one worker per selected compatible GPU in future deployments. Qwen can instead use an explicitly validated backend sharding topology when one request/model needs multiple devices. The currently described H200 target is one GPU, so its service concurrency must be measured rather than inferred from general multi-GPU support. One shared GPU still needs stage-level residency management. See [GPU execution](gpu-execution.md) and [CPU/GPU test plan](../tests/CPU_GPU_TEST_PLAN.md).

## Migration to H200

First rerun the pinned development preset and fixed test set, then change placement, precision, runtime or checkpoint one at a time with regression tests. Measure actual quality, memory, cold/warm latency and concurrency. The provisional 40-second total/20-second correction budget is not a measured SLA.

## Generation on the 8 GB profile (R3)

`dev.yaml` keeps `generation_pipeline.enabled: false`, `max_concurrent_heavy_stages: 1`, `interruption_policy: fail`, enhancement `mode: "off"` and an enhancement window of 300 s inside a 600 s stage deadline. Enhancement with `unload_when_idle` and `idle_grace_seconds: 0` cold-starts the VLM each time; an overrun falls back to the original prompt and caps the job `enhancement_timeout`. No 8 GB generation run has been measured (`not_run`). Details: [generation-pipeline.md](generation-pipeline.md).
