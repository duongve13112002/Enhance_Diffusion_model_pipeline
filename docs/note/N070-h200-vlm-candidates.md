# N070: Open VLM candidates for the H200 profile

Access date for all URLs: 2026-10-08. This is source research only; no weights were downloaded or run. The project target is one H200 with 141 GB, shared by planner, verifier and optional prompt enhancement. Benchmark scores are vendor-reported and are not R3-E2E evidence.

## Candidates

| Candidate | Published facts | Fit and limits |
|---|---|---|
| Qwen3.5-27B | Apache-2.0; 262,144 native context (extended to 1,010,000); image-text model; Qwen reports it exceeds Qwen3-VL on visual understanding. [Card](https://huggingface.co/Qwen/Qwen3.5-27B) | Strong first H200 candidate; official vLLM and SGLang support shown in card. Image count/pixel limit depends on processor/runtime and is not a fixed universal number. |
| Qwen3.5-35B-A3B | Apache-2.0 family; model card reports 35B total / 3B active (family comparison). [Card](https://huggingface.co/Qwen/Qwen3.5-35B-A3B) | Sparse active compute may improve throughput; weight residency is still based on total parameters. Assume it fits bf16 with KV/cache headroom, to measure. |
| Qwen3.5-122B-A10B | Apache-2.0 family; 122B total / 10B active. [Card](https://huggingface.co/Qwen/Qwen3.5-122B-A10B) | Largest practical quality challenger; bf16 weights alone ~244 GB and fp8 ~122 GB (decimal parameter estimate), so single 141-GB H200 fp8 has little room for vision activations/KV and is not established as viable. |
| Qwen3-VL-32B-Instruct | Apache-2.0; visual grounding, localization, OCR and visual reasoning claims/benchmarks. [Card](https://huggingface.co/Qwen/Qwen3-VL-32B-Instruct) | Mature comparator and explicit visual-grounding task fit; 32B weights estimate ~64 GB bf16 / 32 GB fp8 before runtime overhead. |
| InternVL3.5-38B | MIT license; multilingual multimodal model and reported benchmark table. [Card](https://huggingface.co/OpenGVLab/InternVL3_5-38B) | Independent-family comparator; 76 GB bf16 / 38 GB fp8 estimated weights. Verify image tiling/token expansion and structured response behavior in chosen runtime. |
| Llama 4 Scout | Llama 4 Community License; MoE with 17B active and 109B total, long-context claims. [Card](https://huggingface.co/meta-llama/Llama-4-Scout-17B-16E-Instruct) | License is not Apache/MIT; 218 GB bf16 / 109 GB fp8 estimated weights makes fp8 H200 residency tight after cache/vision overhead. Include only if licensing accepted. |

Context and maximum image resolution are not interchangeable: each processor can expand/crop images into variable visual tokens. No source inspected here establishes a common request-level image-count ceiling across these candidate/runtime pairs. Treat any assumed maximum as **assumption** until pinned runtime tests.

## Serving and structured output

| Runtime | Documented support | Qualification note |
|---|---|---|
| vLLM | OpenAI-compatible chat/completions and structured outputs via guided JSON/schema choices; Qwen3.5 card lists vLLM compatibility. [Structured outputs](https://docs.vllm.ai/en/latest/features/structured_outputs.html), [card](https://huggingface.co/Qwen/Qwen3.5-27B) | Verify exact multimodal model revision, schema constraints with image inputs, and `response_format` behavior in pinned build. |
| SGLang | OpenAI-compatible API; Qwen3.5 card includes launch examples and multimodal use. [Docs](https://docs.sglang.ai/) | JSON mode/grammar is documented, but exact Qwen3.5 vision-plus-schema behavior needs a smoke test. |
| llama.cpp | OpenAI-compatible server with multimodal support only for supported architectures/quantizations. [Server](https://github.com/ggml-org/llama.cpp/tree/master/examples/server), [multimodal](https://github.com/ggml-org/llama.cpp/tree/master/tools/mtmd) | Qwen3.5 GGUF and projector support, schema-constrained generation, image preprocessing and quality parity are not established by the cited general docs. Treat as unqualified for H200 recommendation. |

## Memory estimates and benchmark evidence

Weight-only estimate: parameter count × 2 bytes for bf16, × 1 byte for fp8; these omit vision tower, scales, allocator fragmentation, KV cache, activations and server buffers. They are arithmetic estimates, not observed VRAM results. Smaller Qwen3.5 weights: 27B ≈54 GB bf16/27 GB fp8; 35B ≈70/35 GB. Thus 27B and 35B appear plausible on 141 GB; 122B fp8 is uncertain. For 8 GB, only the already selected Qwen3.5-2B quantized GGUF is a plausible project default; larger candidate feasibility is **assumption**, not asserted.

Qwen3.5 cards publish language and visual benchmark tables, including visual perception/reasoning comparisons; Qwen3-VL reports grounding/localization benchmarks; InternVL3.5 reports multimodal benchmark results. These are benchmark-suite scores, not proof of instruction-level editing verification or false-pass rate. Sources: [Qwen3.5-27B](https://huggingface.co/Qwen/Qwen3.5-27B), [Qwen3-VL-32B](https://huggingface.co/Qwen/Qwen3-VL-32B-Instruct), [InternVL3.5](https://huggingface.co/OpenGVLab/InternVL3_5-38B). Numbers are omitted where the live cards' table values cannot be frozen reliably in this note.

## Ranked recommendation

1. **Qwen3.5-27B bf16**, primary R3-E2E challenger: Apache license, image+text, adequate estimated H200 headroom, one family for planning, verification and enhancement.
2. **Qwen3.5-35B-A3B**, throughput/quality challenger if pinned runtime supports it and measured peak leaves shared-service reserve.
3. **Qwen3-VL-32B-Instruct**, grounding-focused comparator; compare localized-object/count/attribute verification, not only general VQA.
4. **InternVL3.5-38B**, independent architecture and license comparator.
5. **Qwen3.5-122B-A10B**, fp8 exploratory quality ceiling only; H200 memory fit and concurrency unverified.

Before selecting: on the same pre-registered R3-E2E prompts/images, measure planner requirement recall and invalid-plan rate; verifier false-pass/false-fail per requirement and preservation; prompt-enhancement adherence and regression; calibration; image-size/token limits; bf16/fp8 drift; cold/warm latency p50/p95; peak VRAM under one and concurrent requests; batching and cancellation; schema compliance under multimodal requests. Compare the 2B dev default and leading product references under the existing user-judged criteria. Keep a single shared model's stage prompts and budgets separate; model capability does not grant authority.

## Evidence status

Official model cards and runtime documentation accessed 2026-10-08. Licenses, parameter counts, native contexts and stated benchmark claims are documented facts as stated by publishers. Weight arithmetic, fit rankings and R3-E2E recommendations are inference. Exact image limits, deployed structured output, shared-stage quality, concurrency, latency, and H200 peak memory remain unverified assumptions pending pinned live qualification.
