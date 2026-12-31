> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 research notes task

## Current status

Documentation research complete; notes are source-based and not live-qualified. Access date: 2026-10-08.

## What was already done

Read CLAUDE.md section 10, docs/note/README.md, N016, N033, N052, N064, lessons digest and PM policy. Added N070 (H200 VLM candidates), N071 (Qwen-Image-2.1 generation serving) and N072 (FLUX.2 H200 editing variant) with dated source links and fact/inference distinctions; registered all three in docs/note/README.md.

## Sources table

| Source | Used for | Status |
|---|---|---|
| https://huggingface.co/Qwen/Qwen3.5-27B and sibling Qwen3.5 cards | License, context, architecture and published benchmark claims | Official cards read 2026-10-08 |
| https://huggingface.co/Qwen/Qwen3-VL-32B-Instruct | Grounding and visual benchmark claims | Official card read 2026-10-08 |
| https://huggingface.co/OpenGVLab/InternVL3_5-38B | Candidate/license/benchmark | Official card read 2026-10-08 |
| https://docs.vllm.ai/en/latest/features/structured_outputs.html ; https://docs.sglang.ai/ ; https://github.com/ggml-org/llama.cpp/tree/master/examples/server | Runtime and structured output support | Official docs/repo read 2026-10-08; exact multimodal schema behavior unverified |
| https://github.com/QwenLM/Qwen-Image-2.1 ; https://github.com/vllm-project/vllm-omni/blob/main/docs/serving/image_generation_api.md ; https://github.com/vllm-project/vllm-omni/blob/main/recipes/Qwen/Qwen-Image.md | Request fields, settings, resources and scheduling | Official repos/docs read 2026-10-08; most published VRAM/latency is baseline Qwen-Image, not 2.1 |
| https://github.com/sgl-project/sglang/blob/main/docs/docs/sglang-diffusion/index.mdx | SGLang diffusion API existence | Official overview read 2026-10-08; field semantics unverified |
| https://github.com/black-forest-labs/flux2 and linked official model cards/licenses | FLUX.2 variants, licenses, capabilities and runtime | Official repo/cards read 2026-10-08 |

## Open questions

- Pin and verify candidate model revisions, runtime versions and exact image-token/image-count limits.
- Measure Qwen3.5 bf16/fp8 peak VRAM, schemas with image input, concurrency and R3-E2E score on H200.
- Resolve SGLang-Diffusion and WeeLLM generation field semantics for Qwen-Image-2.1; verify 2.1 resource/latency directly on 8 GB and H200.
- Verify exact FLUX.2 local adapter reference caps, mask semantics, quantized component layouts, commercial licensing and performance on both target profiles.
- Run pre-registered R3-E2E human-rated comparisons and false-pass analysis; no note claims quality acceptance.

## Configuration audit

Documentation-only: no runtime setting or implementation changed; no configuration rows apply. All numerical memory projections are explicitly labeled estimates/assumptions, not settings or measurements.

## Checks

| Check | Result |
|---|---|
| Documentation source review | Completed; official URLs and access date recorded in notes |
| Tests | `not_run` — documentation-only task, user explicitly requested no tests |
| Runtime/GPU/provider runs | `not_run` — user prohibited model loading and runtime calls |
| Downloads/installs | `not_run` — prohibited by user |

## Handoff labels

- **Current status:** Research notes written; no live qualification.
- **What was already done:** Three notes and index entries; source claims qualified, inference separated.
- **What the next agent must do:** Resolve open questions through pinned source inspection and authorized target-hardware/R3-E2E qualification before changing deployment selections.
- **What must not be repeated:** Do not present estimates, publisher benchmarks, or general OpenAI compatibility as pinned runtime/live evidence.
