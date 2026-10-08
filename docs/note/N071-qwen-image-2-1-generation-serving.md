# N071: Qwen-Image-2.1 text-to-image serving

Access date: 2026-10-08. Research only; no install, download or inference. This complements N016/N033/N052/N064 and covers generation endpoint compatibility. Project decision 185 requires Qwen-Image-2.1 generation, with optional configured VLM prompt enhancement (decision 186).

## Endpoint parameter evidence

| Field | vLLM-Omni `/v1/images/generations` | SGLang-Diffusion | WeeLLM pinned runtime |
|---|---|---|---|
| `prompt` | Documented required string. [API](https://docs.vllm.ai/projects/vllm-omni/en/latest/serving/image_generation_api/) | OpenAI-compatible server documented; exact generation schema not established by the reviewed SGLang overview. [Docs](https://github.com/sgl-project/sglang/blob/main/docs/docs/sglang-diffusion/index.mdx) | Existing project notes cover managed serving but do not establish this generation route's exact fields. N016/N033. |
| `size` | Documented `WxH` string; Qwen 2.1 online example uses `1024x1024`. | Exact field/alias not verified in primary endpoint schema. | Exact field/alias not verified. |
| `num_inference_steps` | Documented extension; Qwen 2.1 official example uses 40. | Exact support unverified. | Exact support unverified. |
| guidance | `guidance_scale` and `true_cfg_scale` documented extensions, latter may be ignored if unsupported; official Qwen recipe uses true CFG 4.0 in example. | Exact mapping/support unverified. | Exact mapping/support unverified. |
| `seed` | Documented integer; Qwen example uses 42. | Exact support unverified. | Exact support unverified. |
| `negative_prompt` | Documented extension. | Exact support unverified. | Exact support unverified. |
| `n` | OpenAI `n` documented 1-10. | Exact support unverified. | Exact support unverified. |

The Qwen-Image-2.1 upstream repository shows `vllm serve Qwen/Qwen-Image-2.1 --omni` with `size`, 40 steps, seed and step-execution flags; the API guide lists negative prompt, guidance, true CFG and `n`. Sources: [Qwen-Image-2.1 repository](https://github.com/QwenLM/Qwen-Image-2.1), [vLLM-Omni API](https://github.com/vllm-project/vllm-omni/blob/main/docs/serving/image_generation_api.md). Do not infer that same fields are supported by SGLang or WeeLLM from OpenAI-compatible branding. A compatibility adapter must test sent-versus-effective values.

## Recommended settings and resources

| Topic | Documented evidence | Interpretation |
|---|---|---|
| Steps | Official Qwen-Image-2.1 serving example uses 40 steps; generation UI code uses a step setting. [Repo](https://github.com/QwenLM/Qwen-Image-2.1) | Start at 40 for quality comparison; sweep lower settings only as a measured latency/quality tradeoff. |
| Guidance | Upstream vLLM recipe demonstrates true CFG 4.0 and guidance 4.0; do not assume these two fields are interchangeable. [Recipe](https://github.com/vllm-project/vllm-omni/blob/main/recipes/Qwen/Qwen-Image.md) | Pin semantic mapping and test with fixed seeds. The runtime may ignore unsupported extensions. |
| Resolution | vLLM-Omni reports Qwen-Image single-card peak ~60 GiB at 1024², batch 1; upstream generation examples use 1024². [Offline guide](https://github.com/vllm-project/vllm-omni/blob/main/docs/user_guide/examples/offline_inference/text_to_image.md) | This is Qwen-Image baseline evidence, not a Qwen-Image-2.1 measurement. No 8 GB fit is established. |
| H200 | 60 GiB published baseline is below 141 GB, but the source does not specify H200 or Qwen-Image-2.1. | H200 fit is likely; **assumption** until 2.1-specific peak memory with actual profile. |
| 8 GB | No cited source demonstrates Qwen-Image-2.1 full model fitting 8 GB. | Treat as unsupported absent a qualified offload/quantized package. Do not extrapolate from 8 GB label. |
| Latency | vLLM recipe publishes 2×B200 figures for Qwen-Image, sequential request concurrency 1, 1024², 20 steps (BF16 mean 2.696s, FP8 2.663s). [Recipe](https://github.com/vllm-project/vllm-omni/blob/main/recipes/Qwen/Qwen-Image.md) | Not Qwen-Image-2.1, not H200, not 40 steps, not R3 workload; no latency claim for target profile. |
| Concurrency | vLLM-Omni documents step-execution scheduling, compatible-request batching and `max_num_seqs`; upstream 2.1 example shows `--step-execution --max-num-seqs 8`. [API](https://github.com/vllm-project/vllm-omni/blob/main/docs/serving/image_generation_api.md), [Qwen repo](https://github.com/QwenLM/Qwen-Image-2.1) | Supports an implementation path, not proof of overlap or throughput for pinned runtime/model; measure queue delay, batch composition and per-request fairness. |
| Prompt enhancement | Qwen-Image-2.1 repo includes separately served PE-T2I/PE-I2I components/scripts. [Prompt rewrite](https://github.com/QwenLM/Qwen-Image-2.1/tree/main/prompt_rewrite) | This is upstream prompt rewrite evidence; it is not evidence of a required/default rewrite or of the project-selected VLM guidance. Keep configured VLM enhancement optional per decision 186. |

## Recommendation and qualification

Use vLLM-Omni as the first externally reproducible generation-serving candidate because upstream explicitly documents the Qwen-Image-2.1 generation route. WeeLLM remains the pinned managed runtime only after it implements and qualifies the same field semantics; its exact generation support is currently unverified. Evaluate SGLang-Diffusion as a separate adapter after confirming its exact 2.1 route and field schema from pinned source. These are recommendations/inference, not an approved change to deployment identity.

Run on actual 8 GB profile and H200 separately: model load and peak VRAM, cold/warm p50/p95 at 1024² and approved aspect ratios, 40-step baseline, seeds/reproducibility, guidance and negative-prompt semantic tests, `n`, malformed/out-of-range fields, concurrent requests, cancellation and cleanup, quality under pre-registered R3-E2E user judgments. Record runtime commit, artifact hashes, GPU/driver, dtype/quantization, exact request and effective parameters. No 8 GB performance or H200 quality acceptance is established here.

All published fields, examples, resource and benchmark figures are documented source facts as qualified above. Runtime equivalence across the three services, H200 projections, and generation quality are assumptions pending pinned live tests.
