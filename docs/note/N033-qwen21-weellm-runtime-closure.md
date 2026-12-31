# N033: Qwen-Image-2.1 WeeLLM Runtime Closure and 8 GB Behavior

**Status:** Local closure proof, bounded numerical ConvRot check and Windows RTX 5070 Laptop (8 GB) live diagnostics and qualification, 2026-09-25. Revised the same day after independent QA (admission tokenizer, parent residency, budget-rule scope); re-qualified. Agent work under user delegation (R2 WP4). No Linux or multi-GPU run; image quality is not certified.

## Question and purpose

Can the pinned WeeLLM `df785ea5` / Diffusers `e0118ade` pair run Qwen-Image-2.1 from the selected project-local components on the 8 GB development GPU, what exactly must be proven before compute, and which settings bound its memory and time? The answers drive `qwen21_component_mapping.py`, `qwen21_editor.py`, `qwen21_qualification.py`, the `qwen-image` route in `configs/dev.yaml` and `configs/qwen-image-2-1.example.yaml`.

## Sources and evidence

- Installed pinned source (code inspection): Diffusers `e0118ade` `QwenImage21Pipeline.__call__`, `QwenImage21Transformer2DModel`, `AutoencoderKLQwenImage21`; WeeLLM `df785ea5` `WeeImageToImagePipeline`, the Qwen21 GGUF key map, the Qwen3-VL text streamer and its `comfy_quant` handling; Transformers `Qwen3VLForConditionalGeneration`.
- Local files under `models/editors/qwen-image-2.1/`, verified by size and SHA-256 against the four pinned manifests in `configs/artifacts/`:
  - official metadata snapshot, `Qwen/Qwen-Image-2.1@b3179ad3…`;
  - transformer `qwen-image-2.1-Q4_K_M.gguf`, 4,604,557,984 bytes, community revision `9413f0d8…`;
  - text encoder int8 ConvRot Qwen3-VL-8B safetensors, 9,350,798,360 bytes, same community revision;
  - official F32 VAE `vae/diffusion_pytorch_model.safetensors`, 1,350,989,512 bytes (chosen over the community BF16 VAE, which shares no tensor names with the official class; N020).
- Live experiments on this machine: closure proof (8.7 s), ConvRot numerical check (`.tmp/wp4/convrot_check.json`), five scratch diagnostics d1-d5 (`.tmp/wp4/diag/`), then the bound qualifications listed in `tasks/archive/closed-20261231/R2_WP4_QWEN_IMAGE_21_BACKEND_TASK.md`.

## Findings

### Closure proven before compute

`prove_qwen21_closure` meta-instantiates the pinned classes from the official configuration and compares them with the local file headers:

| Component | Result |
|---|---|
| Transformer GGUF | 297 raw tensors; types Q4_K 165, Q6_K 64, BF16 68; every raw name maps through the pinned `QwenImage21KeyMap` to exactly one model parameter with the exact shape; 297 of 297 parameters covered. |
| Text encoder | 750 expected model tensors, 748 loaded; the two unused names are `lm_head.weight` and `model.language_model.norm.weight` (not read by the pinned text-encoding path; the closure requires exactly these two). 254 int8 layers, each with an F32 scale and a `comfy_quant` marker; every marker parses as `int8_tensorwise`, ConvRot, group size 256. |
| VAE | 238 of 238 official F32 tensors with exact names and shapes. |

The base qualification report now carries this closure summary, and its validator rejects any count that differs from the pinned package.

### ConvRot dequantization

WeeLLM `df785ea5` undoes the ConvRot rotation. For two sampled layers the relative error against a float reconstruction was 0.0023/0.0022 on CPU and 0.0028/0.0027 on GPU, against a BF16 rounding floor of 0.0017. The rotation matrix is orthogonal to machine precision. This is a sampled numerical check, not proof for all 254 layers; the marker closure above covers every layer structurally.

### Pipeline semantics

- `QwenImage21Pipeline.__call__` has no `mask_image` and no `strength`. The adapter therefore advertises instruction/reference editing only (`mask_transport=none`) and rejects a configured `guidance_scale` or `strength`. `true_cfg_scale` stays 1.0 because no negative prompt is supplied.
- The output can be RGBA; the adapter flattens it over white and checks geometry and finiteness.
- Outside-support preservation is not native. Strict correction verification will usually reject a full-image regeneration until WP11 `deterministic_composite` exists.
- WeeLLM "ready" is the point where `backend.load()` returns: `WeeImageToImagePipeline.from_pretrained` has built the streamed pipeline, the loaded components have been checked against the configured files and exact transformer coverage, the call signature has been audited and the finite guards installed. No denoising step has run. The child writes the WP5 ready frame there, which ends the startup deadline. WeeLLM still streams transformer blocks to the GPU during denoising, so "ready" does not mean every weight is resident. Inside the child, the tokenizer loads lazily during the batch's CPU-only validation, after `ready` and before any GPU work. The parent service loads its own admission tokenizer at construction (see below).

### Memory and time on 8 GB (scratch diagnostics)

| Run | Geometry, steps | KV cache | Batch | Load s | Inference s | Board peak MiB | Torch peak allocated | Child RSS |
|---|---|---|---|---|---|---|---|---|
| d2 | 512, 8 | on | 1 | 9.4 | 47.5 | 5,536 | 4.83 GiB | 4.49 GB |
| d3 | 1024, 20 | on | 1 | 11.5 | 141.4 | 4,706 | 3.93 GiB | 4.52 GB |
| d4 | 1024, 20 | on | 2 | 12.2 | 271.3 | 7,754 | 7.04 GiB (8.13 GiB reserved) | 4.66 GB |
| d5 | 1024, 20 | off | 2 | 46.3 | 336.1 | 4,620 | 3.14 GiB | 4.66 GB |

The KV cache costs about 3 GB of VRAM per batch item. With it enabled, a two-item batch at 1024 reaches the edge of the 8 GB card. The development profile therefore disables it (`qwen_image.use_kv_cache: false`) and keeps `max_batch_size: 2`, trading about 24% more inference time (336 s against 271 s for the batch) for about 3 GB less VRAM. d5's 46 s load was an outlier against 9-12 s in the other runs; the bound qualification measures startup separately. d1 failed before compute in the adapter's runtime-component check ("Qwen text encoder does not read the configured file"). The check was corrected before d2.

### Admission and micro-batching

Parent-side admission counts prompt tokens with the pinned tokenizer. In the first service qualification the tokenizer loaded lazily inside the first caller's admission. That took 4.7 s, while a warm admission check takes 1-2 ms, so the second caller missed the 10 ms batch window and the two requests ran as separate batches. The managed service now loads the admission tokenizer when it is constructed (CPU only, once, under a lock), so concurrent first callers can share a micro-batch.

**Parent residency (QA revision).** The first fix loaded the admission tokenizer with `transformers.AutoTokenizer`, which imported Torch and Transformers into the long-lived parent service. Measured with `.tmp/wp4/measure_parent_rss.py` on this host (a fresh interpreter, project-local TEMP):

| Loader | Parent RSS before -> after | Load time | Imports | New TEMP entries |
|---|---|---|---|---|
| `AutoTokenizer.from_pretrained(processor/)` | 47.9 -> 726.6 MiB (+678.7) | 4.53 s | torch, transformers | `torchinductor_ADMIN` |
| `tokenizers.Tokenizer.from_file(processor/tokenizer.json)` | 48.1 -> 81.8 MiB (+33.7) | 0.46 s | neither | none |

The parent now uses the Rust `tokenizers` library only (`tokenizers==0.23.2`, pinned in `requirements-editor.txt` and already in both Windows locks). The HTTP qualification shows the same effect for the whole served process tree: peak RSS 5,478,842,368 B before and 4,756,717,568 B after. The child still uses the pipeline's own tokenizer; admission only decides admit or reject.

Parity with the pinned `AutoTokenizer` (code inspection plus a probe over 14 prompts x 1-3 condition images, including Vietnamese, CJK, emoji, combining marks, zero-width characters, whitespace runs and 5,000 characters): identical token IDs, identical system-token drop (14), identical `<|image_pad|>` ID (151655) and identical position budgets. A prompt containing a literal special token is rejected the same way by both. The unit tests `test_qwen21_editor.py::test_admission_tokenizer_matches_the_pinned_autotokenizer`, `::test_prompt_token_limit_boundary_matches_the_pinned_autotokenizer` (100 admitted, 101 rejected) and `::test_rope_frame_boundary_matches_the_pinned_autotokenizer` (frame 8,191 admitted, 8,192 rejected) run against the local pinned processor files and skip when those files are absent. The re-qualified candidates are byte-identical to the earlier runs for the same seeds.

### Prompt limit

`max_prompt_tokens` bounds the user prompt's tokens under the pinned processor tokenizer, and the configured value may not exceed the transformer's RoPE table (8,192 positions, artifact-bound). In addition, the adapter rebuilds the pinned prompt template, drops the system tokens as the pipeline does, and adds every condition image's frame advance. It then rejects a request whose target frame would reach position 8,192 and alias into the negative half of the table. An over-long prompt returns `prompt_too_long` before GPU work, and the base qualification proves that rejection.

## Decision impact and tradeoffs

- Official F32 VAE instead of the community BF16 VAE: no structural remap, no precision downgrade, at the cost of a 1,350,989,512-byte VAE (about twice the community BF16 file).
- KV cache off in the 8 GB profile, as explained above. It can be enabled per route on a larger GPU.
- References are bounded by what the base report exercised. The dev route has references disabled; the example profile qualifies exactly one ordered reference.
- The load-time job rule (job >= planning + ordered routes x candidate stage, with edit rounds covering every ordered route) is necessary but not sufficient. It does not bound queue waits before a job starts, waits for a shared resource-domain gate or GPU lease, or teardown overlap between routes, so a job can still reach its deadline. Profiles therefore keep a non-zero margin above the rule (dev 360 s; the C06 example 60 s) and the job deadline stays the authoritative runtime bound.
- Dev production order (PM decision pending user confirmation, R2 WP4 QA): the Qwen route stays defined, enabled and production-eligible with current evidence, but is not in `ordered_service_ids`, so dev correction never spends GPU time on it before WP11 exists. Restoring it is a config-only change (see `configs/README.md`).
- See `implementation-notes.md` (R2 WP4 entries) for these and the other decisions.

## Validation still required

- Linux and H200 runs (`not_run`); multi-GPU dispatch is exercised only by the CPU scheduler tests.
- Qwen Research License review before any production release.
- Image-quality review of Qwen candidates, and WP11 composite before strict correction can accept them.

## Index update

Row N033 added to `docs/note/README.md`.
