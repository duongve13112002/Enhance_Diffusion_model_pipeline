# N064 Precision formats per model and DINO vision-encoder serving

Status: research complete for the questions below; several cells marked `unconfirmed`. Updated 2026-10-08. Owner: delegated researcher. Supersedes: none.

## Question and purpose

- A: which precisions and formats does each project model support, and does bfloat16 vs float16 change embeddings?
- B: can DINOv2/DINOv3 be served as a separate network service (vLLM, SGLang, TEI, Infinity, Triton, TorchServe, Ray Serve, LitServe), or should DINO become a family in the existing managed-embedding service?
- Used by: per-model `dtype`/quantization configuration design, N4 preservation pilot follow-up, embedding service family decision.

## Sources and evidence

All accessed 2026-10-08. Evidence type is **documentation** unless stated. Caveat: pages were read through a fetch tool that returns a model-generated summary, not verbatim text; cells that matter for a release decision must be re-checked on the page itself. Library versions: the repo pins transformers 5.17.0; the docs read were `main`/`latest` and may be newer (version drift unconfirmed). No code was run and nothing downloaded.

| ID | Source | Used for |
|---|---|---|
| S1 | https://huggingface.co/google/embeddinggemma-300m | EmbeddingGemma 1 precision warning, QAT |
| S2 | https://huggingface.co/google/embeddinggemma-2 | EmbeddingGemma 2 precision, license, sizes |
| S3 | https://huggingface.co/docs/transformers/main/en/quantization/overview | transformers quantization matrix |
| S4 | https://huggingface.co/docs/transformers/main/en/quantization/finegrained_fp8 | FP8 GPU requirement |
| S5 | https://huggingface.co/docs/transformers/main/en/model_doc/dinov2 and `.../dinov3` | DINO classes, torchao int4 example |
| S6 | https://huggingface.co/facebook/dinov2-base, https://huggingface.co/facebook/dinov3-vitl16-pretrain-lvd1689m | DINO license, gating, weight dtype |
| S7 | https://huggingface.co/facebook/sam3 and transformers `model_doc/sam3` | SAM 3 dtype, license |
| S8 | https://huggingface.co/docs/diffusers/main/en/quantization/overview and `.../gguf` | diffusers quantization, GGUF |
| S9 | https://huggingface.co/black-forest-labs/FLUX.2-dev, `.../FLUX.2-klein-4B` | FLUX.2 dtype, license |
| S10 | https://huggingface.co/diffusers/stable-diffusion-xl-1.0-inpainting-0.1, https://huggingface.co/madebyollin/sdxl-vae-fp16-fix | SDXL inpainting fp16 |
| S11 | https://huggingface.co/Qwen/Qwen-Image-Edit-2509, `.../Qwen-Image-2.1` | Qwen Image dtype, license |
| S12 | https://huggingface.co/Qwen/Qwen3-Embedding-0.6B, https://huggingface.co/Qwen/Qwen3.5-2B, https://huggingface.co/unsloth/Qwen3.5-2B-GGUF | Qwen embedding and VLM |
| S13 | https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/quantize/README.md, `.../tools/mtmd/README.md` | llama.cpp quant types, mmproj |
| S14 | https://docs.vllm.ai/en/latest/models/pooling_models/embed.html, `.../models/supported_models/`; vLLM `vllm/model_executor/models/registry.py` (main, raw) | vLLM pooling and registry |
| S15 | https://docs.sglang.io/docs/supported-models/embedding_models.md | SGLang embedding list |
| S16 | https://github.com/huggingface/text-embeddings-inference (README) | TEI |
| S17 | https://github.com/michaelfeil/infinity (README) | Infinity |
| S18 | Triton user guide index; https://docs.ray.io/en/latest/serve/index.html; https://github.com/Lightning-AI/LitServe; https://github.com/pytorch/serve | other servers |
| S19 | https://ai.meta.com/resources/models-and-libraries/dinov3-license (via search snippet only) | DINOv3 license (not read in full) |
| S20 | Repo: `src/image_correction/config.py` lines 1251, 1776, 3508; `qwen_embedding_backend.py` lines 143-163 | existing dtype settings (code inspection) |

## Findings

### A. Precision and format per model

Legend: Doc = stated by a source; Gen = generic capability of the library for any model (not tested on this model); `unconfirmed` = no source read.

| Model | Native weights | Preferred / warning | Other precisions and formats | Licence / gating |
|---|---|---|---|---|
| Qwen3.5-2B VLM (GGUF) | BF16 and F32 safetensors (S12) | none found | unsloth GGUF: BF16, Q8_0, UD-Q8_K_XL, Q6_K, Q5_K_*, Q4_*, IQ4_*, Q3_K_*, Q2/IQ2 (S12). llama-quantize also lists IQ1_*, F16 (S13); requantizing a quantized file degrades quality, quantize from F16/BF16/F32 (S13). mmproj is a separate GGUF matched to the architecture, made with `convert_hf_to_gguf.py --mmproj` (S13); its available precisions and any fp16 caveat are `unconfirmed` (neither page lists them) | Apache-2.0 |
| SAM 3 (`Sam3Model`) | F32 safetensors, ~0.9B (S7) | transformers video examples load with `dtype=torch.bfloat16`; image examples use default (S7) | Gen: torchao/bitsandbytes via transformers (S3). fp16 behaviour, fp8, ONNX/TensorRT: `unconfirmed` | gated, licence "other" (SAM licence; terms not read) |
| SDXL inpainting 0.1 (diffusers) | fp16 variant on card (S10) | card loads `float16`, `variant="fp16"`; stock SDXL VAE gives NaN in fp16, fixed by `madebyollin/sdxl-vae-fp16-fix` (S10). bfloat16 on the SDXL UNet: `unconfirmed` | diffusers backends: bitsandbytes 4/8-bit, GGUF, quanto, torchao (S8). ONNX/TensorRT `unconfirmed` | CreativeML OpenRAIL++-M |
| FLUX.2 dev | BF16 (S9) | bfloat16 in all examples | official 4-bit `diffusers/FLUX.2-dev-bnb-4bit` (text encoder + DiT, VAE bf16) (S9); GGUF per-component via `from_single_file` + `GGUFQuantizationConfig(compute_dtype=...)`, pipeline-level GGUF unsupported (S8); GGUF types BF16, Q2_K..Q6_K, Q4_0/1, Q5_0/1, Q8_0 (S8) | FLUX Non-Commercial, gated |
| FLUX.2 klein 4B | BF16 (S9) | bfloat16; ~13 GB VRAM per card, so CPU offload needed on 8 GB (S9) | 54 community quantizations listed; no official fp8/nvfp4 mentioned on the card (S9) | Apache-2.0 (klein 9B is non-commercial) |
| Qwen Image Edit (2509) | BF16, 20B (S11) | bfloat16 in all examples; no quantization guidance | same diffusers backends as above (Gen, S8); 23 community quants (S11) | Apache-2.0 |
| Qwen-Image-2.1 | BF16, 7B DiT (S11) | bfloat16 | `QwenImage21Pipeline` in diffusers is the only documented path; fp8 variants and SGLang/vLLM-Omni serving not mentioned on the card (S11) | Qwen Research License |
| Qwen3-Embedding-0.6B | BF16 (S12) | card shows both fp16 (TEI `--dtype float16`, flash-attn example) and BF16 weights; left padding | no GGUF on card; Gen quantization (S3) | Apache-2.0 |
| EmbeddingGemma 2 | BF16, 740M total (S2) | **do not use float16** (NaN or silently degraded embeddings); bfloat16 recommended where supported, float32 otherwise (S2) | quantization not described on the card; Matryoshka truncation is separate (S2) | Apache-2.0, not gated per page |
| EmbeddingGemma 1 (reference) | F32 (S1) | "activations do not support float16" (S1) | official QAT Q4_0, Q8_0, mixed (int4 + int8 attention); MTEB multilingual 61.15 full vs 60.93 Q8_0, 60.62 Q4_0 (S1) | Gemma terms, gated |
| DINOv2 S/B/L/G | F32 (base: 86.6M) (S6) | no dtype warning on card or transformers doc (S5) | Gen: transformers doc shows `TorchAoConfig(Int4WeightOnlyConfig)` on `Dinov2ForImageClassification` (S5); bitsandbytes, quanto, FP8 as Gen (S3); `torch.jit.trace` supported, 1e-4 mismatch (S5). ONNX/TensorRT export `unconfirmed` | Apache-2.0, open |
| DINOv3 (ViT S to 7B, ConvNeXt T to L) | F32 (S6) | none on card; Meta trained with bf16 and fp8 matmuls (S6) | same Gen options; transformers doc shows torchao int4 on `facebook/dinov3-vit7b16-pretrain-lvd1689m` (S5); classes `DINOv3ViTModel`, `DINOv3ConvNextModel` (S5) | **DINOv3 License** (custom, gated: contact-info form) (S6); commercial use appears allowed, terms and an Aug 2025 date seen only in a search snippet (S19), full text not read |
| Newer Meta DINO | none found | | search found no DINO release after DINOv3 | |

Cross-cutting facts:
- FP8 in transformers: fine-grained FP8 needs compute capability >= 9 (Hopper), DeepGEMM fast path on SM90+/SM100+ (S4). The 8 GB laptop GPU architecture was not given; FP8 on it is `unconfirmed`; the H200 (Hopper) qualifies.
- transformers quantization matrix (S3): bitsandbytes 4/8 (CUDA, CPU), torchao 4/8, optimum-quanto 2/4/8, GPTQModel 2/3/4/8, AWQ 4 (needs calibration, "serializable" yes), FBGEMM_FP8/FINEGRAINED_FP8 8, GGUF as loader with notes. Whether each backend works for a vision encoder (no `nn.Linear`-only assumption) is not stated by S3; only torchao is shown on DINO (S5).
- diffusers (S8): `PipelineQuantizationConfig` backends `bitsandbytes_4bit`, `bitsandbytes_8bit`, `gguf`, `quanto`, `torchao`; prequantized loaders also AutoRound, Nunchaku Lite, ModelOpt, SDNQ. GGUF weights stay low-bit and are dequantized to `compute_dtype` per forward; optional CUDA kernels (~10%) require `DIFFUSERS_TRUST_REMOTE_KERNELS` opt-in and may change numerics (S8). That kernel download is from the Hub and conflicts with project-local artifact rules (CLAUDE.md section 6), so it must stay disabled.

bf16 vs fp16 effect on embeddings:
- Documented: EmbeddingGemma forbids fp16 (S1, S2). SDXL VAE overflows in fp16 (S10). Both are range (overflow) problems, which is the structural difference: bf16 keeps fp32 range with ~3 decimal digits, fp16 has more mantissa but small range.
- No primary source found that measures bf16 against fp16 embedding outputs on the same model. Related: Vespa reports bf16 vector storage with no retrieval loss vs fp32 (storage, not inference; search snippet only). A Hugging Face blog finds retrieval can be equal while vector cosine drops under quantization (does not test fp16). Treat the effect for DINO as **unmeasured**; the project must measure per-image cosine vs float32 and top-k overlap itself.

### B. Serving DINO-family encoders

| Server | DINOv2/v3 status | API shape for images | Batching | Multi-GPU | Precision | Windows / Linux |
|---|---|---|---|---|---|---|
| vLLM | not supported as a pooling model: registry has no `dino` entry (grep of `registry.py` main, S14); image embedding models listed: `CLIPModel`, `SiglipModel`, `Phi3V`/VLM2Vec, Qwen3-VL-Embedding, nemotron-VL, e5-v (S14). Generic `Terratorch` pooling entry exists (geospatial) (S14). Transformers backend "works for embedding models" but vision-only encoders are not stated (S14); `unconfirmed` | `/v1/embeddings` takes images only through chat-style `messages` + `image_url`, not `input` (S14) | yes (engine) | yes (engine) | `--dtype` auto/bf16/fp16/fp8 (Gen) | Linux; native Windows `unconfirmed` |
| SGLang | no DINO. Embedding list: EmbeddingGemma, E5, GTE-Qwen2, Qwen3-Embedding, BGE, GME (text+image), CLIP (S15) | `/v1/embeddings`, `input` = list of `{"text"}` / `{"image": url}` objects, `--is-embedding`, chat template for GME (S15) | yes | yes | Gen | Linux; Windows `unconfirmed` |
| HF TEI | text models only listed (BERT, XLM-R, Qwen2/3, Gemma3, ModernBERT...); image input not mentioned (S16). `unconfirmed` for vision | text only | token-based dynamic batching, `--max-batch-tokens` (S16) | not documented | `--dtype float16/float32` (bfloat16 appears only in ROCm example) (S16) | Docker/Cargo; Windows not mentioned |
| Infinity | CLIP/SigLIP supported; "plain vision models" explicitly unsupported, DINO not mentioned (S17). Engines: torch (sentence-transformers or AutoModel compatible), optimum (ONNX/TensorRT), ctranslate2 (BERT only) (S17) | REST route for images `unconfirmed` (README documents only Python `image_embed`) | dynamic batching (S17) | `unconfirmed` | `dtype="auto"`, float32 shown; int8, fp8 (H100) "experimental" (S17) | Windows `unconfirmed` |
| NVIDIA Triton | model-agnostic: TensorRT, ONNX Runtime, PyTorch, Python backends (S18); a DINO export is user-built | KServe v2 HTTP/gRPC; OpenAI frontend exists (S18) but not for vision embeddings (`unconfirmed`) | dynamic batching (S18) | instance groups (Gen, `unconfirmed` on page read) | per backend (TensorRT fp16/int8/fp8, Gen) | Linux containers; Windows `unconfirmed` |
| TorchServe | any PyTorch handler | custom | batched inference REST/gRPC (S18) | not core | any | **archived, read-only since 2025-08-07, no security patches** (S18); reject |
| Ray Serve | any Python model (S18) | custom (write own FastAPI route) | dynamic request batching (S18) | multi-GPU, fractional GPUs, autoscaling (S18) | any | Windows `unconfirmed` |
| LitServe | any model (S18) | custom; "OpenAI compatibility" feature listed (S18) | batching (S18) | multi-GPU autoscaling (S18) | any | Windows `unconfirmed` |

Existing managed-embedding service (code inspection, S20): families `qwen3_embedding` and `embeddinggemma2`; `dtype` setting already `Literal["float32","float16","bfloat16"]` with default `"bfloat16"` at `config.py:1251`; OpenAI-style `/v1/embeddings`; torch dtype resolved by `getattr(torch, settings.dtype)` at `qwen_embedding_backend.py:143`. The `config.py` literal does not forbid float16 for embeddinggemma2 by itself; whether another validator does was not traced (line 2343 area, `unconfirmed`).

## Decision impact and tradeoffs

Facts first, then judgement (marked J).

Facts:
- None of the off-the-shelf OpenAI-compatible engines (vLLM, SGLang, TEI) lists DINOv2 or DINOv3; Infinity explicitly excludes plain vision models. Only generic servers (Triton, Ray Serve, LitServe) can host DINO, and only with project-written code.
- DINO needs only `Dinov2Model` / `DINOv3ViTModel` forward plus an image processor, which the repo already uses for DINOv2 (transformers 5.17.0).
- DINOv3 is gated with a custom licence; DINOv2 is Apache-2.0.

Recommendation (J):
1. **Add a `dino` family to the existing managed-embedding service** (image modality only, `/v1/embeddings` with image input in the service's own format, same auth, HTTPS, lifecycle, micro-batching and GPU lease). Reasons: no third-party engine supports it, the service already implements the project's deployment rules (CLAUDE.md section 8), and a new framework adds a Linux-only or archived dependency. Cost: we own batching and multi-GPU dispatch, which the embedding service already needs for the other families.
2. Do **not** adopt vLLM/SGLang/TEI/Infinity for DINO; revisit if upstream adds a DINO pooling entry (re-grep `registry.py`).
3. Triton/TensorRT only as a later performance option after measuring that the PyTorch path is a bottleneck; TorchServe rejected (archived); Ray Serve and LitServe add a framework without a project need.
4. Precision: make `dtype` per-family validated config. Default bfloat16 where the model card or source allows it; reject float16 for EmbeddingGemma (documented). For DINO allow float32/bfloat16/float16 but default float32 for the N4 reference until a measured bf16 delta (cosine vs fp32, top-k overlap on the pilot set) is recorded. Quantization (int8/int4/FP8/GGUF) should be exposed only for components with a qualified path: GGUF for the Qwen3.5 VLM and per-component diffusers GGUF; bitsandbytes/torchao/FP8 only after an explicit qualification test per model, never inferred from the generic matrix.
5. DINOv3 adoption needs a user decision on the DINOv3 License review (gated, custom terms) before any download.

Affected files if accepted (not edited here): `src/image_correction/config.py` (family literal, per-family dtype validator), `qwen_embedding_backend.py` (new backend class), embedding example profile, tests with non-default dtype override and fp16-rejection for embeddinggemma2.

## Validation still required

- CPU: unit test for per-family dtype validation (float16 rejected for embeddinggemma2, accepted for dino); config override tests.
- GPU (8 GB laptop, then H200): DINOv2 S/B/L/G cosine and top-k overlap, bfloat16 and float16 vs float32 on the N4 pilot images; peak VRAM per size (giant on 8 GB is `unconfirmed`).
- Re-read primary pages (not summaries) for: SAM 3 licence text and fp16 behaviour, DINOv3 licence text, mmproj precisions for Qwen3.5-2B, TEI vision support, Infinity REST image route, vLLM Windows status, SDXL inpainting bf16 behaviour, Qwen3-Embedding fp16 safety.
- ONNX/TensorRT exports for every model above: not investigated.

## Index update

PM to add a row to `docs/note/README.md`: N064, purpose "per-model precision/format matrix and DINO serving options", usage "dtype configuration design, embedding service DINO family decision", verification "documentation only via summarized page reads, no live runs; several cells unconfirmed".
