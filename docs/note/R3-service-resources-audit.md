# R3 service resources audit (decision 364; R-254, R-255)

Read-only audit; nothing was changed or run. Labels: **[CI]** code-inspected, **[D]** vendor docs (Sources), **[A]** assumption. Paths are under `src/image_correction/` unless stated.

## Step 0

- **Unknowns:** five open questions at the end, each with a default. **Finish line:** every service has an evidenced row; block, refusals, host/service split, three topologies and batches exist. **Configuration impact:** none (documentation only); field names are a proposal.

## 1. Headline findings

1. **No VRAM accounting at host level.** `gpu-lease/2` is one exclusive OS lock per CUDA index (`gpu_lease.py:124`, `acquire` 258-330). It time-shares whole GPUs and never sees a budget; sharing "when budgets fit" (364(2)) needs a new ledger. [CI]
2. **Sharing today is a binary:** `GpuSharingSettings.mode` is `dedicated` (never waits, a shared GPU is refused) or `host_lease` (waits on the lock) (`config.py:618`, `_validate_gpu_sharing` 766). `validate_host_service_set` refuses a `dedicated` GPU claimed twice (`host_service_set.py:178`). [CI]
3. **A budget field exists in only some services, in four units:** editor WeeLLM float GB (`weellm_vram_budget_gb`, `weellm_vram_reserve_gb`, `minimum_device_vram_gb`, `maximum_vram_fraction`), DINO and embedding integer bytes (`max_vram_bytes_per_worker`, `max_ram_bytes`), warm pool bytes (`WarmPoolSettings`, `config.py:665`), Vast host decimal bytes plus MiB headroom (`vast_host.py:1052`). SAM 3, VLM and SDXL have none. [CI]
4. **Device ids use three formats:** int `gpu_ids` (segmentation, editor, `execution`), `"CUDA0"` strings (VLM `server_device`, `server_gpu_devices`), `"cuda:N"`/`"CUDAn"`/`"cpu"` strings (DINO and embedding `device_ids`). Physical PCI-bus indexes with `CUDA_DEVICE_ORDER=PCI_BUS_ID` and refusal of ambient `CUDA_VISIBLE_DEVICES` is a sound base to keep (`resource_envelope.py:63`, `editor_process.py:427`). [CI]
5. **A hard in-process VRAM cap exists only in DINO** (`dino_backend.py` ~204-290, 405-467): lease, `memory_allocated==0` baseline, `set_per_process_memory_fraction`, `mem_get_info` free >= budget, peak check per batch, allocated==0 and reserved<=baseline on close with `release_evidence`. It is the reference to generalise. [CI]
6. **Host-set membership is `sam3 | editor | vlm | embedding`** (`GpuServiceKind`, `host_service_set.py:36`). DINO, knowledge, correction, reranker and OCR are not members; DINO builds its own `GpuLeaseManager` and does not publish `gpu-lease/2`. [CI]
7. **Embedding has no own section.** `embed-serve` is configured from `knowledge.embedding` (`KnowledgeEmbeddingSettings`, `config.py:4594`; `knowledge_runtime.py:114`, `embedding_server.py:530/608`), and the knowledge service can still host a managed Qwen embedding in process (`knowledge_server.py:182-189`, `knowledge_production.py:457-479`). This is the split 364(3) removes. [CI]
8. **Reranker and OCR do not exist:** zero matches in `src/`, `configs/`, requirements, REQUIREMENTS and architecture. They start on the new block. [CI]
9. **Source ceilings to classify (decision 315):** `weellm_vram_budget_gb le=64` (refuses an H200 budget above 64 GB), `minimum_device_vram_gb le=128`, `MAX_QWEN_GPU_DEVICES`, `server_gpu_layers le=1000`, `context_size le=262144`, DINO `idle_timeout_seconds le=0`: `defect` until proven otherwise. [CI]

## 2. Per-service inventory

Columns: **(a)** own process, versioned HTTP, no shared filesystem; **(b)** `cpu`/`cuda` from profile; **(c)** explicit GPU ids, per-device workers; **(d)** per-GPU VRAM budget, admission, hard cap; **(e)** sharing vs exclusive; **(f)** unload on drain, release proof. Y = present, P = partial, N = missing.

| Service | (a) | (b)(c) | (d) | (e) | (f) |
|---|---|---|---|---|---|
| **SAM 3** (`SegmentationSettings` `config.py:1561`, `sam3_service.py` ~500-720) | Y: `sam3-serve`, `schema_version "0.1"`; `service_profile: sam3` (`config.py:7181`) | Y: `device`, `gpu_ids`, `gpu_count`, `max_gpu_workers == gpu_count`; one child per slot on `cuda:{gpu_ids[i]}` (`sam3_adapter.py:593`) | **N**: no budget, no cap; warm pool only measures residency after the fact | P: `gpu_sharing` dedicated/host_lease; member kind `sam3` | Y: child exit frees VRAM (process exit); warm pool optional |
| **VLM gateway** (`VisionSettings` `config.py:1068`, `qwen_service.py:175`, `vlm_gateway.py`) | Y: `vlm-serve`, `protocol_version "v1"`, `/v1/chat/completions`, `/v1/service-info`; but a single-host profile runs replicas inside the correction process (`generation_pipeline_runtime.py:1030`) | Y: `placement`, `server_device`/`server_gpu_devices` as `CUDAn`; `replica_device_groups()` replicated or sharded; CPU forces `server_gpu_layers == 0` | **N**: footprint only sized by `--ctx-size`, `--parallel`, `--n-gpu-layers`; `warm_footprint` feeds the execution pool, no budget field; no library cap (see 3.2) | P: lease per replica (`VLM_LEASE_LABEL`); member kind `vlm` | Y: replica stop = process exit |
| **Embedding** (`embed-serve`; `qwen_embedding_backend.py:555-604`, `gpu_lease.py:761-800`) | P: own server, `v1`, `/v1/service-info`, but configured under `knowledge.embedding` | Y: `device_ids` `cuda:N`/`cpu`, `worker_count`; CPU takes no lease | P: `_admit_resources` (:568) requires budget >= weights and free >= budget; `_max_memory` (:604) passes HF `max_memory` = placement cap, **not** an allocator cap | P: member kind `embedding`; `LeasedBackendFactory` lease before load, release after `aclose` | Y: lease released after unload; no allocated==0 proof |
| **Knowledge** (`knowledge_server.py:182-189`) | P: `knowledge-serve`, `"knowledge-v1"`; may host embedding in process (Qwen3 only; EmbeddingGemma 2 must be external) | in-process path inherits embedding fields | via embedding path only | not a host-set member | via embedding path |
| **Editor SDXL** (`editor_service.py:1451`, `editor_process.py:427,637`, `editor_worker.py:118`) | Y: `editor-serve`, contracts "0.1"/"0.2" | Y: `gpu_ids`, one compute child per device slot, `SlotGpuLeases` slot i -> `gpu_ids[i]` | **N**: `requested_device_vram_gb=None` for SDXL; only `minimum_device_vram_gb`, `maximum_vram_fraction`, `enable_model_cpu_offload`; RAM cap by process-tree RSS (`_enforce_process_memory` :637), no VRAM equivalent; warm pool checks `cuda_reserved_bytes` post hoc (`_warm_refusal` :1044) | P: member kind `editor`; only SDXL may use the warm pool | Y: child exit (`releases_memory_by_process_exit`) |
| **Editor FLUX.2 / Qwen-Image-2.1** (WeeLLM) | Y: same service | same | **P**: `weellm_vram_budget_gb` is a library-level cap (float GB, `le=64`); `enable_model_cpu_offload` refused for streamed components | Heavy: refuse warm pool; one child per slot | Y: child exit |
| **Gemini editor/generator** | cloud route, no checkpoint | n/a | n/a (budget is calls, not VRAM) | n/a | n/a |
| **DINO** (`DinoSettings` `config.py:4993`, `dino_server.py`, `dino_service.py`, `dino_backend.py`) | Y: own `api` listener (`DinoApiSettings` :4949); no `gpu-lease/2` publication | Y: `device_ids`, `worker_count` | **Y**: `max_vram_bytes_per_worker`, `max_ram_bytes`, allocator fraction cap, peak check (item 5) | P: `gpu_sharing`; example profiles use `host_lease` with `host_service_set: null`; not a host-set member | **Y**: allocated==0 / reserved<=baseline proof, `unload_when_idle` |
| **Correction/orchestrator** (`generation_pipeline_runtime.py:1030`, `ExecutionSettings` `config.py:5508`) | Y standalone (`service_profile: correction`, `/v1/...`); full single-host `dev.yaml` keeps managed-local in-process hosting | `execution.gpu_ids`; managed sections must lie inside it (`config.py:9680-9714`) | pool budgets only (`WarmBudgets.admits`, `resources.py:100`) | `SharedGpu`/`SharedGpuLeases` (`resources.py:155`) | `ResourceManager`/`AsyncResourceManager`; unload on drain |
| **Reranker** (planned) | N: no code | N | N | N | N |
| **OCR: Surya, PaddleOCR-VL** | Y: `ocr_server.py` front, worker subprocesses per slot ([R3-ocr-readers.md](R3-ocr-readers.md)) | see note | see note | see note | see note |

Notes: (1) The `*-b3-single-gpu` example profiles set `gpu_sharing.mode: dedicated` while all four members select GPU 0; how `validate_host_service_set` accepts this is **not reconciled** (comments mention a `best_effort` launcher) [A]. (2) `configs/dev.yaml` and `linux-h200.yaml` not read in detail. (3) The Vast host's `VramWatcher` (`vast_host.py:1644`) samples nvidia-smi and kills the process group on overrun: the only library-independent cap, host-level only [CI].

## 3. Can the library hard-cap VRAM in process?

| Library | Hard cap? | Evidence |
|---|---|---|
| PyTorch (SAM 3, SDXL via diffusers, DINO, embedding) | **Yes, allocator only.** `torch.cuda.set_per_process_memory_fraction(fraction, device)`: allowed = total * fraction; exceeding raises OOM in the allocator. The CUDA context and non-PyTorch allocations are not counted [D] (the docs say it limits the caching allocator; the context exclusion is also stated in `process_memory.py:99-106` [CI]). The 2.14 notes also list `PYTORCH_ALLOC_CONF` `per_process_memory_fraction` and `throw_on_cudamalloc_oom` (reject one request without killing the process) [D]. Installed torch version not checked [A]. |
| llama.cpp `llama-server` (VLM) | **No hard cap.** Sizing controls: `-ngl` (`auto`/number/`all`), `--ctx-size` (0 = model), `--parallel`, `--device`, `--split-mode`, `--tensor-split`, `--main-gpu`, `--cache-type-k/v`. `--fit` (default on) "adjusts unset arguments to fit device memory", `--fit-target` margin per device (default 1024 MiB), `--fit-ctx` floor 4096 [D, master README]. Our command sets ctx, parallel and layers explicitly, so `--fit` has little to adjust; presence in pinned build b10883 is unverified [A]. A budget is a **sizing check plus the watcher**; the service says `cap: none`. |
| diffusers (SDXL, FLUX.2, Qwen-Image) | **No cap by flag.** `enable_model_cpu_offload()` (single GPU, whole models, smaller saving, faster) and `enable_sequential_cpu_offload()` (single GPU, "extremely slow"); `device_map="balanced"` with `max_memory={0:"1GB"}` is a placement cap across GPUs and cannot be combined with `.to()`/offload without `reset_device_map()` [D, v0.41.0]. A budget for SDXL = allocator fraction in the child plus an offload choice. WeeLLM already has its own `vram_budget_gb` [CI]. |
| HF/accelerate `max_memory` (embedding) | Placement cap only (weights), not activations [CI + D]. Pair with the allocator fraction. |
| Surya | **Correction (R3 O1-O5, [R3-ocr-readers.md](R3-ocr-readers.md)): Surya 0.17.1 runs in process inside a worker subprocess (torch detector and recognizer from `models/ocr`); no vLLM, Docker or `SURYA_INFERENCE_URL` server is used.** The following was the planning-time reading of the docs: recognition goes to a separate OpenAI-compatible server (vLLM via Docker + NVIDIA Container Toolkit on NVIDIA, llama.cpp on CPU/Apple); `SURYA_INFERENCE_URL` attaches to an existing server; detection is a torch model with `DETECTOR_BATCH_SIZE` (auto, override to control VRAM). No CUDA/driver version or minimum VRAM stated [D]. Auto-spawned Docker conflicts with CLAUDE.md sections 4 and 6, so attach to a server we start [A]. |
| PaddleOCR-VL (runs in its own worker venv, see [R3-ocr-readers.md](R3-ocr-readers.md); **planning-time reading, superseded by B4:** the reader runs through Transformers 5.19.0 `AutoModelForImageTextToText` on torch 2.14.0+cu130 in `.venv-ocr-paddle` (`requirements-ocr-paddle.txt`; the venv listing shows no `paddlepaddle` package), so the Paddle pin and the `gpu:N` string below do not apply to it; the torch device string is `cuda:N`) | `paddlepaddle-gpu==3.2.1` or newer (never CPU and GPU builds together); Python 3.9-3.13; Paddle/Transformers need compute capability >= 7.0 and CUDA >= 11.8; vLLM >= 8.0 and CUDA >= 12.6; SGLang and FastDeploy 8.0 <= CC < 12.0 and CUDA >= 12.6; vLLM/SGLang/FastDeploy not native on Windows (Docker); no VRAM figure; device string `gpu:N` [D]. An RTX 5090 (CC 12.0) being excluded from SGLang is my inference [A]. |

Consequence: library capability is a code fact, so the profile may only pick a `cap` the service supports; otherwise refuse.

## 4. Proposed reusable resource block

One pydantic model `ResourceSettings`, same name and keys in every service profile (R-255: all keys required, none defaulted from source). Bytes everywhere; no GB floats; ids are physical PCI-bus integers.

```yaml
resources:
  device: cuda                     # cpu | cuda
  gpu_ids: [0]                     # physical PCI-bus ints, unique, ascending; [] iff cpu
  workers_per_gpu: 1               # >= 1; total workers = len(gpu_ids) * workers_per_gpu
  gpu_vram_budget_bytes: {0: 6442450944}  # keys == gpu_ids exactly; allocator-level budget of EACH worker process on that GPU
  gpu_reserve_bytes: 1073741824    # per worker process headroom for its CUDA context and fragmentation
  ram_budget_bytes: 8589934592
  cpu_threads: 4
  share: time_shared               # exclusive | time_shared | budgeted
  cap: allocator_fraction          # allocator_fraction | library_budget | watcher | none
  lifecycle:
    unload: on_drain               # on_drain | warm
    idle_timeout_seconds: null     # required (> 0) iff warm, null otherwise
    release_proof: allocator_zero  # allocator_zero | process_exit
```

`share` generalises today's `gpu_sharing`: `exclusive` = `dedicated`, `time_shared` = `host_lease`, `budgeted` is new. The existing `lease_directory`, `lease_timeout_seconds` and `host_service_set` move to the host profile (below); services keep only `share`.

**Refusal cases (all fail at load, before any model touches a GPU):**
1. `device: cpu` with non-empty `gpu_ids`, non-empty budgets, `cap != none`, or `share != exclusive`; `device: cuda` with empty `gpu_ids`.
2. `gpu_ids` duplicated, unsorted, negative, or an id not listed in the host profile; a legacy id string (`CUDA0`, `cuda:0`) is refused, adapters translate (`--device CUDAn`, `cuda:N`, Paddle `gpu:N`).
3. `gpu_vram_budget_bytes` keys differ from `gpu_ids`, a value is <= 0, or `workers_per_gpu * (budget + reserve)` exceeds the host-declared total of that GPU (budget and reserve are per worker process; fix-round F2).
4. `share: budgeted` and the sum of co-resident budgets plus reserve on a GPU exceeds its total; `share: exclusive` and any other member claims that GPU; a `time_shared` member whose own budget alone does not fit; any phase (one `time_shared` holder, or the `budgeted` group) that does not fit beside the bytes the other members keep resident while idle (S4 review F4; CUDA-context size reasoned, GPU round to measure).
5. `cap` not in the service's declared capability set (e.g. `allocator_fraction` for VLM, `library_budget` for SAM); `cap: none` is allowed only with an explicit `none` and is reported in `/v1/service-info`.
6. `lifecycle.unload: warm` without a positive `idle_timeout_seconds`, or warm for a service whose capability table forbids it (FLUX, Qwen-Image); `release_proof` not supported by the service.
7. Heavy-model services (FLUX.2, Qwen-Image-2.1) with `share != exclusive`.
8. Ambient `CUDA_VISIBLE_DEVICES`/`NVIDIA_VISIBLE_DEVICES`, or `CUDA_DEVICE_ORDER` not `PCI_BUS_ID` (existing `validate_managed_cuda_environment`).
9. `ram_budget_bytes` or `cpu_threads` missing or non-positive.
10. At admission: a declared GPU is absent, or free memory is below `budget + reserve` when a worker process starts (checked again for each worker).

**Obligations per `cap`:** `allocator_fraction` = `budget/total` in each worker process (`total` = the device's own `total_memory`, which PyTorch multiplies the fraction by; the profile total only where that is unknown), set after the lease, before load, peak checked per batch (DINO pattern); `library_budget` = value passed to WeeLLM; `watcher` = nvidia-smi sampler kills the process group on overrun (`vast_host.py:1644` generalised; Windows per-process reporting **unverified** [A]); `none` = sizing check only.

### Host profile versus service profile

| Host profile (one per machine, `configs/hosts/*.yaml`) | Service profile (one per service) |
|---|---|
| `gpus: [{id, vram_total_bytes}]` (cross-checked against nvidia-smi); `lease_directory` (under `.tmp`); `lease_timeout_seconds`; member list (all kinds incl. `dino`, `reranker`, `ocr`) | `resources` block above; `service_profile`; `api` listener; model/artifact sections |
| Owns the ledger: lease files `gpu-<i>.lock` plus a ledger entry (label, pid, budget bytes) written under the lock (`gpu-lease/3`) | Declares its claim only |
| Admission per GPU (`resource_admission.py`): a member needs `workers_per_gpu * (budget + reserve)` (budget and reserve per worker process); `exclusive` claims the GPU alone; otherwise the GPU runs one `time_shared` holder or the `budgeted` group at a time, and each phase plus what the other members keep resident while idle (`allocator_zero`: `workers_per_gpu * reserve`; `warm`: full need; `process_exit`: 0) <= total | Service re-runs admission against the ledger before load |

### Examples (illustrative budgets, not measured; every figure needs a GPU round)

**1x8 GB (user's GPU, `total` ~8 GiB):** all services `share: time_shared`, GPU 0, `workers_per_gpu: 1`; each budget fits beside the reserves of the members that unload to `allocator_zero` (a `process_exit` member keeps nothing) (VLM `cap: none`, others `allocator_fraction`; SDXL adds offload); the lease serialises heavy models as today.

The block shown in section 4 is this example.

**1xL40S (46068 MiB = 48305799168 bytes):** `embedding` (4 GiB) and `dino` (8 GiB) and `sam3` (12 GiB) `budgeted` co-resident with a 2 GiB reserve; `vlm` `budgeted` at 16 GiB with `cap: none` plus `watcher`; editor SDXL `time_shared`; FLUX.2 `exclusive` on GPU 0 only when the others are stopped, so the host member list must not co-schedule them (refusal 4 and 7).

**8xH200 (141 GB class):** FLUX.2 `exclusive` on GPUs 0-3 (`workers_per_gpu: 1`, budget per GPU, the `le=64` ceiling removed); `vlm` replicated `budgeted` on GPUs 4-5; `sam3` and `dino` `budgeted` on GPU 6; `embedding`, `reranker`, `ocr` `budgeted` on GPU 7. Every GPU's ledger sum is checked.

## 5. Migration plan

Runs after R3-CONFIG-EFFECT-FOLLOWUP Batches 4-5 (decision 364(4)). Each batch migrates the committed profiles in the same change, with refusal tests per new key and no fallback to old keys.

| Batch | Scope | Risk | Notes |
|---|---|---|---|
| B0 | `ResourceSettings`, host profile model, pure admission function, unit conversion; Hypothesis property test of the admission invariant; no behaviour change | Low | Classify the nine ceilings of finding 9 here. Bug-class pre-mortem (concurrency, platform, units) required. |
| B1 | DINO and embedding onto the block (closest to bytes already); standalone `embedding` section; knowledge in-process embedding kept for tests only (364(3)) | Medium | Breaks `knowledge.embedding` keys and the example profiles; knowledge and embedding profiles move together. |
| B2 | Ledger `gpu-lease/3`: budget admission under the lock, `budgeted` mode, host-set kinds `dino`, `reranker`, `ocr`; stale-entry cleanup on holder death | **High** | Cross-process, Windows (`msvcrt`) and Linux (`flock`) lock semantics, fail-closed unload; two fresh reviewers (CLAUDE.md section 13). |
| B3 | SAM 3, VLM and editors onto the block; editor GB floats to bytes; `allocator_fraction` in SAM and SDXL children; VLM sizing check + `cap: none`/`watcher` | Medium-high | Editor/Qwen/VLM code: read `tasks/EDITOR_VLM_RULES.md` first; WeeLLM `vram_budget_gb` mapping must stay bit-compatible. |
| B4 | Reranker and OCR built on the block from the first line (artifact pins, GPU build and CUDA constraints from section 3, separate Paddle venv) | Low-medium | Needs B0-B2; GPU live tests `not_run` without hardware. **As implemented:** OCR was already on the block (B2), so B4 adds no OCR key; the reranker and the restorer, in-process members of the concept pool (decision 411), moved onto `resources` plus `gpu_lease` with the pool-level release proof `allocator_zero_on_drain` (see [R3-concept-wiring.md](R3-concept-wiring.md)). |
| B5 | Generalise `VramWatcher` into the optional `cap: watcher` path; 8 GB and H200 GPU smoke of admission and release | **High** (live) | Windows per-process accounting unverified; report separately, `not_run` where unavailable. |

**B2 as implemented (awaiting review; [task](../../tasks/archive/closed-20261231/R3_SERVICE_RESOURCES_TASK.md)).** The ledger is `gpu_ledger.py` (`gpu-lease/3`; the marker protocol stays `gpu-lease/2`). The host file is `host-resources/1`, with declared per-GPU totals: the 8 GB total is measured with `nvidia-smi`, the H200 total is the datasheet figure and unmeasured. `budgeted` is DINO and OCR only, needs an enforced cap and a host file, and refuses SAM 3, editor and VLM co-tenancy. `reranker` was refused until B4; since B4 the host-set kinds `reranker` and `restorer` are in-process concept-pool members read from their own profiles, never serving processes. Liveness is the holder lock, never a PID probe. Lease, ledger and store-lock directories must be on a local filesystem. OCR moved to `resources` plus `gpu_lease`, with an H200 per-worker budget of 20 GiB. Behaviour: [GPU execution](../gpu-execution.md). Evidence: Windows CPU and real multi-process tests; Linux `flock` rows are CI-only (`not_run` locally); no GPU run.

## 6. Open questions (recommended default first)

1. **Add co-resident `budgeted` sharing, or keep time-sharing only?** Default: add it behind the ledger (B2); the 8 GB profile stays `time_shared`.
2. **Units:** integer bytes only, no GB floats or suffix strings? Default: bytes only.
3. **Budget meaning:** allocator-level budget plus a separate `gpu_reserve_bytes` for the CUDA context? Default: yes (matches DINO and `cuda_memory_facts`); admission uses `budget + reserve` per worker process, `workers_per_gpu * (budget + reserve)` per service on a GPU (fix-round F2; PM review item).
4. **Watcher as the universal fallback cap** for services without a library cap (VLM, SAM, SDXL)? Default: opt-in per profile, refused on Windows until per-process accounting is verified.
5. **Standalone correction GPU use:** keep in-process managed-local hosting only for the full single-host profile (`dev.yaml`)? Default: yes; a `service_profile: correction` profile carries `device: cpu` and no GPU claim.

## Sources
PyTorch 2.14 [`set_per_process_memory_fraction`](https://docs.pytorch.org/docs/2.14/generated/torch.cuda.memory.set_per_process_memory_fraction.html), [CUDA notes](https://docs.pytorch.org/docs/2.14/notes/cuda.html); llama.cpp [server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) (master); diffusers v0.41.0 [memory guide](https://huggingface.co/docs/diffusers/optimization/memory); [Surya](https://github.com/datalab-to/surya); [PaddleOCR-VL](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PaddleOCR-VL.html) (first 100,000 of 160,610 characters read). Repository: `docs/gpu-execution.md` 61-115, `N079-vast-gpu-host.md` 70-108, DECISIONS_INDEX rows 360-364, R-254 to R-257.
