# Inherited Primary-Source Register

This release carries these source entrypoints forward from the supplied v0.5 documents. The English documentation task did not newly verify their current content, pin a tested runtime, download checkpoints or run inference. The coding agent must inspect the exact version actually implemented and record findings under [docs/note](note/README.md).

The source documents describe APIs or components, not proof that this architecture, these prompts, an 8GB configuration or the H200 time budget works. URLs on a main branch are research entrypoints, not production dependency pins.

## S01: Transformers SAM 3 documentation

`https://huggingface.co/docs/transformers/en/model_doc/sam3`

Use: Image concept segmentation, text/box prompts, feature reuse and resolution guidance.

## S02: SAM 3 processor source

`https://raw.githubusercontent.com/huggingface/transformers/main/src/transformers/models/sam3/processing_sam3.py`

Use: Input field names, box conventions, original sizes and postprocessing wrapper.

## S03: SAM 3 image processor source

`https://raw.githubusercontent.com/huggingface/transformers/main/src/transformers/models/sam3/image_processing_sam3.py`

Use: Instance-mask resizing and score/presence processing.

## S04: SAM 3 model source

`https://raw.githubusercontent.com/huggingface/transformers/main/src/transformers/models/sam3/modeling_sam3.py`

Use: Forward signature and vision-feature paths.

## S05: SAM 3 model card

`https://huggingface.co/facebook/sam3`

Use: Access conditions and distinctions between image concept, tracker and video paths.

## S06: SAM 3 artifact listing

`https://huggingface.co/facebook/sam3/tree/main`

Use: Actual checkpoint, processor and configuration artifacts.

## S07: Qwen3.5-2B model card

`https://huggingface.co/Qwen/Qwen3.5-2B`

Use: Image-text behavior and serving/thinking caveats; not a correction benchmark.

## S08: Qwen GGUF publisher artifact listing

`https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/tree/main`

Use: GGUF/projector pairing; the GGUF publisher is not the base-model author.

## S09: llama.cpp server documentation

`https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md`

Use: Serving, templates and structured-output behavior for a specific commit.

## S10: llama.cpp multimodal documentation

`https://raw.githubusercontent.com/ggml-org/llama.cpp/master/docs/multimodal.md`

Use: Projector and image-input serving.

## S11: OpenAI Python SDK

`https://github.com/openai/openai-python`

Use: Client transport and custom base URL; not proof all compatible servers expose every endpoint.

## S12: Gemini image generation and editing

`https://ai.google.dev/gemini-api/docs/image-generation`

Use: Image/text editing, model choices and semantic masking; not proof of binary hard-mask control.

## S13: Gemini Interactions overview

`https://ai.google.dev/gemini-api/docs/interactions-overview`

Use: Endpoint, state and output behavior to verify before pinning.

## S14: Google GenAI Python SDK

`https://github.com/googleapis/python-genai`

Use: SDK interface and transport for the selected version.

## S15: sd-server API documentation

`https://raw.githubusercontent.com/leejet/stable-diffusion.cpp/master/examples/server/api.md`

Use: Local editing transport and declared capabilities.

## S16: sd-server OpenAI-shaped routes

`https://raw.githubusercontent.com/leejet/stable-diffusion.cpp/master/examples/server/routes_openai.cpp`

Use: Source/reference/mask routing; not model-quality evidence.

## S17: SAM 3 configuration source

`https://raw.githubusercontent.com/huggingface/transformers/main/src/transformers/models/sam3/configuration_sam3.py`

Use: Backbone/resolution settings; not a substitute for memory measurement.

## S18: llama.cpp build documentation

`https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md`

Use: Official CMake and CUDA source-build options. Production builds still pin a commit rather than consuming the moving branch.

## S19: llama.cpp Qwen3.5 CUDA/M-RoPE issue

`https://github.com/ggml-org/llama.cpp/issues/25717`

Use: Upstream reproduction evidence for CUDA failures around Qwen3.5 multimodal position handling. The report supports a hypothesis and regression gate; it does not prove an identical root cause on every device.

## S20: llama.cpp multimodal projector fit issue

`https://github.com/ggml-org/llama.cpp/issues/19980`

Use: Projector memory-accounting risk and the documented `--no-mmproj-offload` workaround when GPU placement does not fit or remains unstable.

## S21: vLLM OpenAI-compatible server

`https://docs.vllm.ai/en/latest/serving/openai_compatible_server/`

Use: Chat Completions and Embeddings endpoint shapes for explicitly compatible VLM and embedding deployments; endpoint presence remains model/task dependent.

## S22: vLLM-Omni Image Edit API

`https://docs.vllm.ai/projects/vllm-omni/en/latest/serving/image_edit_api/`

Use: OpenAI Images Edit multipart/base64 contract and documented extension fields. The server may silently ignore unsupported model-specific parameters, so capability probes remain mandatory.

## S23: SGLang Diffusion overview

`https://github.com/sgl-project/sglang/blob/main/docs/docs/sglang-diffusion/index.mdx`

Use: OpenAI-compatible SGLang Diffusion serving entrypoint and supported-family discovery; not evidence that an arbitrary model supports editing or native masks.

## S24: SGLang Qwen Image Edit deployment

`https://github.com/sgl-project/sglang/blob/main/docs/cookbook/diffusion/Qwen-Image/Qwen-Image-Edit.mdx`

Use: Official OpenAI Python `images.edit` example, server-side GPU topology controls and published concurrency evidence for that specific model/version only.

## Research maintenance

Create focused notes when an interface, license, artifact set, device constraint or runtime behavior matters to an implementation decision. Add each note to [the note manager](note/README.md), record its purpose and usage, and link consequential decisions in [implementation-notes.md](../implementation-notes.md). Distinguish inspected documentation, source inspection, mocked contracts and actual live execution.
