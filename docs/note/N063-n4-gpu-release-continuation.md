# N063: N4 library residency and committed GPU continuation

Owner: R3-N4 release fix 2 implementer, GPT-6.1 Sol. Inspected 2026-10-08.
Status: installed-source inspection and CPU-labelled doubles verified; GPU/live acceptance not_run.
Supersedes the fix-1 manual execution-closure and detached-uncommitted-copy proposal, not historical evidence.

## Question and purpose

How can the N4 continuation retain strict allocator and device-free checks while separating persistent CUDA library residency from model ownership, binding every repository implementation file, and retaining interrupts across cleanup owners? Used by n4_preservation.py, n4_pilot.py, n4_gpu.py, n4_binding.py and the PM child script.

## Sources and evidence

No network was used. All sources below are installed under the canonical read-only project .venv/Lib/site-packages. Exact metadata was queried with project Python and the worktree import origin asserted. Python 3.12.10, pip 25.0.1; torch 2.14.0+cu130, Transformers 5.17.0, NumPy 2.5.3, Pillow 12.3.0, pytorch-msssim 1.0.0.

| Installed source | Verified finding and relevant interface | Evidence class |
|---|---|---|
| torch/include/ATen/cuda/detail/DeviceThreadHandles.h, lines 1-16, 56-69, reserve/release bodies | CUDA library handles are lazily reserved per device/thread. The pool retains handles until process termination; thread exit returns them to the pool. Warm-up and inference use the same calling thread, visible device and stream. | Raw installed C++ header |
| torch/include/ATen/cuda/CUDAContextLight.h, lines 85-105 | Separate cuBLAS/cuBLASLt handle getters, workspace maps with DataPtr ownership, clearCublasWorkspaces and chosen-workspace interfaces. Workspace ownership is distinct from handle residency. | Raw installed header; compiled implementation is absent from wheel |
| torch/include/ATen/cudnn/Handle.h | getCudnnHandle() returns the cuDNN library handle. This is not a workspace/handle destruction API. No speculative cuDNN cleanup hook is used. | Raw installed header |
| torch/testing/_internal/common_utils.py, CudaMemoryLeakCheck (3072-3180) | Initializes CUDA before baselines; frees workspaces before empty_cache; explains persistent driver/context and lazy kernel residency. Allocator and device statistics are different evidence. | Raw installed Python |
| torch/_C/__init__.pyi; torch/nn/functional.py; torch/_C/_nn.pyi | _cuda_clearCublasWorkspaces() -> None; conv2d(input, weight, bias, stride), linear(input, weight, bias), layer_norm(input, normalized_shape), softmax(input, dim). torch.matmul returns tensors, inference_mode disables autograd, torch.zeros accepts device/dtype. No invented load/cleanup API. | Installed declarations and function source |
| transformers/models/dinov2/modeling_dinov2.py, lines 139, 153-175, 348-353, 441 | Patch embedding is Conv2d; eager attention is matmul/scale/softmax/matmul; feed-forward/projection use Linear; LayerNorm uses artifact width. Profile admits only eager attention. | Raw installed implementation, no model load |
| Canonical failed GPU report 5c91266a... (exact task path) | Free-byte shortfall 70 MiB; allocator residue 32 MiB. The remaining 38 MiB is consistent with persistent library/kernel residency. The precise ownership of those 38 MiB remains an inference, not a fresh GPU measurement. | Rechecked immutable historical bytes |
| New tracked tests | 38 MiB handle residency is modelled independently of 32 MiB allocator workspaces; one-byte device/allocator leaks still fail. Copied validator attack changes the real decoder from 1 selected pixel to 15, and full-file verification refuses its changed bytes. | Labelled CPU doubles and synthetic attack, not GPU live |

## Findings and decision impact

The warm-up creates only the operation families used by this model path: tiny matmul, bias linear (including the potential Lt route), one artifact-sized patch convolution, artifact-width layer norm, and eager two-token attention. Width/head count and dtype come from validated selected identity; two tokens/one patch are bounded protocol probes. There is no model load, new user knob, workspace-size tuning, memory tolerance or alternative attention implementation. All synthetic tensor owners are dropped, then collection/synchronization/workspace clear/empty_cache run before the post-warm-up baseline. Allocated and reserved bytes must be exactly zero both before and after. This makes the allocator baseline sound: a model-owned allocator allocation cannot be incorporated because no model exists, and any live allocation refuses.

The installed headers substantiate the library-handle lifetime and separate workspace ownership. They do not expose the wheel's compiled cuBLAS/Lt/convolution dispatch bodies. The tiny preamble is not proof that every shape-specific lazy CUDA module/plan is resident. Such additional residency may still fail the strict device-free check; no tolerance or diagnostic-only downgrade is introduced. Actual handle selection, physical release and performance remain GPU not_run. If the strict check still fails, preserve the new failure and return to PM; do not retry or widen the baseline after model load. A separate process-isolated physical-release contract would require another explicit decision.

GPU implementation identity now uses a complete committed blob map of src/image_correction, scripts and configs, plus HEAD and a clean src/scripts/configs assertion (including ignored untracked files). CRLF text is normalized to committed LF; binary bytes require exact equality. Stdlib-only verification precedes the first project import in seal/run entrypoints and repeats before GPU setup, at pilot entry and postflight. CPU base_commit 0e83fa6 remains archival provenance. PM runs a clean detached checkout of the reviewed fix commit with no source overlay. Concurrent malicious mutation of a running checkout is unsupported; pre/post checks detect persistent mutation, not arbitrary transient swaps or a hostile Git/Python installation. PM owns the isolated worktree.

Both canonical predecessor reports are read and digest-verified before sealing. The CPU report must name the supplied original freeze and CPU device; the failed report must remain failed_release. Their fixed full digests and canonical paths are recorded in the new seal/report. No predecessor or CPU freeze is rewritten.

## Validation still required

All live GPU/model/load/download/provider/network operations, after-exit nvidia-smi, Linux/CI and quality/performance acceptance are not_run. The PM script prints the after-exit driver query even after failed Python runs, refuses remaining or unmeasurable process memory, and stops. Windows header-only child-shell overrides were tested with GPU ID 3 and driver timeout 0.7; the complete GPU script was not executed.

## Links

Configuration audit, checks, mutants, exact PM command and four handoff labels: [task section](../../tasks/R3_BOUNDED_DRIFT_TASK.md#n4-release-fix-2). Decisions: [implementation-notes](../../implementation-notes.md). Evidence: .tmp/calibration/r3p-n4fix2-20261008/.
