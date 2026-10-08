# N065 Explicit compute precision, SDXL variants and TF32

Status: R3-PREC attempt 1 candidate; source and bounded CPU evidence, no GPU qualification.
Decision: user 179 (2026-10-08). Full audit/tests: [task](../../tasks/R3_PREC_TASK.md).

## Sources and verified boundaries

| Source, accessed 2026-10-08 | Version / raw evidence | Finding |
|---|---|---|
| [FLUX.2 Klein card](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B), installed pipeline_flux2_klein_inpaint.py | Diffusers 0.41.0.dev0 | BF16 preferred; source accepts dtype-generic F32 compute. No reviewed primary FP16 support: refuse. |
| [Qwen Image 2.1 card](https://huggingface.co/Qwen/Qwen-Image-2.1), pipeline_qwenimage21.py | Same Diffusers | BF16 preferred; F32 source-supported; latents explicitly align to VAE dtype. FP16 refused. |
| [SDXL card](https://huggingface.co/diffusers/stable-diffusion-xl-1.0-inpainting-0.1), pipeline_stable_diffusion_xl_inpaint.py:1687-1717 | Same Diffusers | variant selects files; torch_dtype selects compute. Preserve force_upcast VAE behavior and latent cast, with no VAE replacement or silent workaround. |
| [Qwen embedding card](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B), Transformers loader source | Transformers 5.17.0 | Stored BF16, explicit FP16 card example; F32/BF16 loader support. Precision output equivalence remains unmeasured. Profile dtype defaults unchanged. |
| [EmbeddingGemma 2 card](https://huggingface.co/google/embeddinggemma-2) | Numerical Precision section, raw page | BF16 preferred on native hardware, F32 elsewhere; FP16 may return NaN/degraded vectors. Refusal retained. |
| torch/include/ATen/Context.h:499-514 | Installed 2.14.0+cu130 | Matmul HIGHEST unless TORCH_ALLOW_TF32_CUBLAS_OVERRIDE; cuDNN TF32 true. Explicit service false removes ambient asymmetry; no determinism claim. |
| WeeLLM pipelines/weebasepipeline.py:289-350,396-408,568-595 | Installed 0.1.0 | Explicit F32 honored; unsupported BF16 auto-substituted upstream, now refused by the adapter before weight loading. Upstream VAE F32 behavior retained. Budgets are GB arguments, not inferred bytes. |
| Torch cuda/__init__.py:704-721 | Installed 2.14.0+cu130 | Selected-device context probes the configured GPU and restores the caller device. Tested with a labelled context double, no GPU probe run. |
| E3 scripts/r3_e3_compare_embeddings.py:541-552 | PM reference worktree r3-a2-digest-v2 | Reuse allow_tf32 controlling both flags and requested_allow_tf32 / cuda_matmul_allow_tf32 / cudnn_allow_tf32 evidence. |

These are model-card documentation and installed-source inspection, not live inference.
The supplied inventory incorrectly denied N4 DINO and described Torch defaults;
DINO is present in N4 and is excluded from this task.

## Choices and limits

- SDXL weights_variant is fp16 or none (none means no Diffusers variant suffix). It must equal explicit manifest metadata; approved file closure, exact casing, size/hash and disk contents are checked before loading. Compute float16/bfloat16/float32 does not select files. The existing snapshot remains fp16; selecting none needs a separately pinned complete matching manifest and files. No new weight hashes are invented.
- The SDXL artifact manifest digest changed only to bind variant metadata. This is an artifact identity pin, not a qualification evidence pin; all weight sizes/hashes/revision remain unchanged.
- FLUX/Qwen F32 materialization accounts for four bytes per floating parameter; int64 VAE counters stay eight. Stored artifact quantization is separate from compute_dtype. Newly selectable GGUF F32 conservatively admits the full expanded closure plus configured reserve, until a measured streaming working-set proof exists.
- Each self-hosted Torch load/compute operation applies and reads both TF32 flags. Shared-library scopes restore state on every exit; concurrent matching policies overlap, conflicting policies refuse. No process-global flag remains changed after the scope.
- Candidates record compute_dtype, weight quantization/variant, cast status and observed TF32. SAM records observed flags. Managed embedding records execution precision and TF32 in backend results and logs; EmbeddingRunIdentity binds allow_tf32. Served identities declare allow_tf32 even when false; missing flags are unqualified and refused. Both false and true create new identity digests and need fresh threshold/role evidence.
- Source support permits selection; capability advertising still requires fresh bound qualification. Live fit, quality, numerics, throughput, VAE finite-output behavior and Linux execution are not_run here.
