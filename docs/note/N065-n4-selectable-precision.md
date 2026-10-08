# N065: N4 selectable precision and TF32 provenance

Owner: N4 precision implementer under PM delegation. Inspected 2026-10-08.
Status: offline source inspection and CPU contract verification; GPU qualification pending.

## Question, purpose and usage

Implement decision 179 for exploratory N4 DINOv2 only: canonical float32, float16 and bfloat16, explicit TF32, precision-specific resource admission and evidence. Used by `n4_preservation.py`, `n4_gpu.py`, `n4_pilot.py`, the isolated verifier and PM launcher. This note does not change other services or select/promote a variant.

## Research evidence

No network, GPU call, artifact/model load or download was used. The canonical read-only venv reports Python 3.12.10, pip 25.0.1, torch 2.14.0+cu130, Transformers 5.17.0, NumPy 2.5.3, Pillow 12.3.0 and pytorch-msssim 1.0.0; application import origin was asserted in this worktree.

| Source inspected | Finding | Evidence class / limit |
|---|---|---|
| `git show main:docs/note/N064-precision-formats-and-vision-embedding-serving.md` | DINOv2 published weights are F32; no model-card precision warning was found. Generic library precision support is not model/hardware qualification. | Existing documentation research with summarizer and main/latest version caveats; not fresh web verification. |
| Installed `transformers/modeling_utils.py`, `PreTrainedModel.from_pretrained`, dtype documentation and load path | `dtype` accepts a `torch.dtype`; `local_files_only`, `use_safetensors`, `attn_implementation` and `cache_dir` remain the inspected loader arguments. No `torch_dtype` alias is introduced. | Raw selected-version source; strict CPU loader doubles assert exact keyword and dtype object. |
| Installed `torch/nn/modules/module.py`, `Module.to` | `to(device=..., dtype=...)` casts floating tensors and returns the module; parameters/buffers move to the selected device. | Source inspection; no model loaded. |
| Installed `torch/backends/cuda/__init__.py` lines 159-191 and `torch/backends/cudnn/__init__.py` lines 168-181, 236 | Both `allow_tf32` properties have setters/getters backed by torch C APIs. They are process-global and have potentially different ambient defaults. | Raw Python; real setter/getter calls verified in isolated CPU child processes with restoration, without CUDA discovery/compute. |
| Installed `torch/cuda/__init__.py`, `is_bf16_supported(including_emulation=False)` | Returns a boolean for native support; CUDA device compute capability major >= 8 is admitted. False refuses; no dtype substitution. | Raw source. RTX 5070 Laptop CC 12.0 is supplied by the user; not detected or measured here. |
| Installed DINOv2 implementation and N063 | Warm-up already derives operation shapes and tensor dtype from selected variant/profile. Matmul, linear, conv2d, layer norm and eager attention operations/lifecycle remain unchanged. | Source inspection plus CPU doubles; actual lazy CUDA residency/release remains PM-only. |

## Decisions and assumptions

Committed GPU pilot profiles and per-variant resource defaults now declare bfloat16; `allow_tf32` is required and explicitly false in all pilot profiles. The CPU primary stays float32 and refuses CUDA TF32. Historical PM float16 logs/reports remain unchanged float16 exploratory evidence.

`--dtype` / PM `-Dtype` is an explicit validated invocation override of both pilot precision and resource precision, passed identically at seal and run. With no override, pilot/resource dtype must match. `--allow-tf32 true|false` / `-AllowTf32 true|false` explicitly overrides the required pilot value; omission preserves it. Profiles remain committed and unchanged during invocation. Invalid aliases/case/null/missing configured values refuse rather than normalize or fall back.

Admission retains the existing conservative 16-bit weight reserve equal to the whole pinned F32 safetensors file, including its header. It scales that reserve and configured per-batch workspace by the selected byte width (2 for float16/bfloat16; 4 for float32). This is deliberately more conservative than exact tensor payload sizing, not a peak-memory measurement. Giant requires 6,693,489,080 bytes at 16 bits and 13,386,978,160 at float32, so the latter refuses an 8 GiB free budget before model loading. The pre-mortem's possible native-BF16 artifact undercount is inapplicable to this pinned F32 artifact closure; changing artifact formats is outside this task.

Both TF32 flags are set/read back before warm-up and model load and recorded with selected precision. Each owned scope restores its exact prior process flags on success/failure; tests use isolated children or scoped doubles. No parent-shell state is changed.

`dinov2-library-warmup-v1` remains valid: dtype was already a protocol parameter and the numerical operation sequence, shapes and release criteria are unchanged. Adding explicit TF32 provenance does not redefine those operations. New GPU continuation/report schemas are v3 because precision identity is mandatory; old v2 evidence cannot execute as a new v3 result. The seal, run, pilot and post-run verifier compare selected precision, including its SHA256 identity. Output/worktree/log labels include variant and dtype; all publications remain create-only.

## Required validation and remaining uncertainty

Tracked CPU tests cover defaults, overrides, strict names/types/missing values, per-variant arithmetic, giant float32 refusal, native-BF16 refusal, both TF32 flags/readback/restoration, exact loader kwargs/dtypes, precision identity and stale evidence refusal. Targeted mutation and static-check results are in the task handoff. No live bfloat16 equivalence, quality, speed, VRAM fit/release or CUDA kernel dispatch claim is made. PM must run one selected variant and dtype per invocation after independent review and a reviewed commit.

See [task handoff](../../tasks/R3_BOUNDED_DRIFT_TASK.md#n4-precision-selection) for audit rows, pre-mortem dispositions, checks and the exact PM command.
