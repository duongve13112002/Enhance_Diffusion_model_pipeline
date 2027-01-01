# N081: H200 primary-source facts (VLM, FLUX.2 Klein, Qwen-Image-2.1, runtimes, DINOv3)

Copied verbatim from the unmerged `r3-h200-profile` branch (originally numbered N078 there; renumbered because N078 is taken by the generation pipeline design). Used by `tasks/archive/closed-20261231/R3_H200_PROFILE_TASK.md` and `configs/linux-h200.yaml`. Verification status: documentation research of 2026-10-09, not re-fetched in this task; no profile value cites it as a qualified result.

Accessed 2026-10-09. Documentation only: metadata, file listings, docs and release/source pages. No weights downloaded, nothing run, `.secrets` untouched. Labels: **[Doc]** official doc or model card, **[Meta]** Hugging Face repo metadata or file listing, **[Src]** upstream source inspected at a tag, **[Assump]** assumption or unverified. HF = `https://huggingface.co/<id>` (API: `/api/models/<id>`); revisions are the `main` head sha on the access date, not a project pin. GitHub REST was rate limited mid-task, so some release-ancestry checks are marked partial.

## 1. Qwen3.5-27B (user requirement 202i)

| Fact | Value | Label |
|---|---|---|
| Repo, revision | `Qwen/Qwen3.5-27B`, `fc05daec18b0a78c049392ed2e771dde82bdf654` (2026-04-24) | Meta |
| Licence | Apache-2.0 (`LICENSE` in repo, 11343 B); not gated | Meta |
| Architecture | `Qwen3_5ForConditionalGeneration`, 64 layers (gated delta-net + gated attention), vision tower depth 27, 262144 ctx native | Meta (config.json) |
| BF16 weights | 11 shards `model.safetensors-0000N-of-00011.safetensors`; 27,781,419,504 BF16 + 8,448 F32 params; shard bytes sum 55,563,022,432 (~51.7 GiB) | Meta |
| Closure files | `config.json`, `generation_config.json`, `model.safetensors.index.json`, `tokenizer.json`, `tokenizer_config.json`, `vocab.json`, `merges.txt`, `chat_template.jinja`, `preprocessor_config.json`, `video_preprocessor_config.json`, `LICENSE` (24 files total) | Meta |
| Vision | Yes: image-text-to-text, "Causal Language Model with Vision Encoder"; images and video | Doc |
| Fit | BF16 weights ~55.6 GB < 141 GB H200; KV and activations not measured. Hybrid linear attention keeps KV small | Assump |
| Sibling FP8 | `Qwen/Qwen3.5-27B-FP8` `97f5941bf617e31c5e237364a8602ce3f03a551a` (F8_E4M3 24.7B params) | Meta |
| Newer same-size siblings | `Qwen/Qwen3.6-27B` (`6a9e13bd...`, 2026-04-24), `Qwen/Qwen3.8-27B` (`1d4bf0f2ff6012fd82039f2fa52739d0dd7c60c0`, 2026-08-14), both Apache-2.0, same architecture, BF16 | Meta |

| Runtime | Support evidence | Minimum release | Label |
|---|---|---|---|
| vLLM | Row `Qwen3_5ForConditionalGeneration` (T+I+V) in https://docs.vllm.ai/en/latest/models/supported_models/ . PR #34110 "Adding Support for Qwen3.5 Models" merged 2026-02-09 (merge `9562912c`). Release `v0.17.0` (2026-03-07) contains that commit by ancestry; `v0.16.0` (2026-02-25) reported "diverged", so its inclusion is **unconfirmed** | v0.17.0 verified; model card says only "main branch" | Doc, Src |
| SGLang | PR #18489 merged 2026-02-09 (merge `27c44765`); `v0.5.9` (2026-02-24) contains it by ancestry | v0.5.9 (earlier tags not checked) | Src |
| llama.cpp | PR #19468 "[MODEL] support qwen3.5 series" merged 2026-02-10T16:00Z; first release after is `b7990` (2026-02-10T21:22Z), ancestry not checked. Official 27B-class GGUF with `mmproj` exist for Qwen3.8 at `ggml-org/Qwen3.8-27B-GGUF`; no official-org Qwen3.5-27B GGUF was checked | ~b7990 (**unconfirmed**) | Src, Meta |
| Transformers | Model card requires latest/main; config says `transformers_version 4.57.0.dev0`; `AutoModelForMultimodalLM` | no number stated | Doc |

Model card serve commands (https://huggingface.co/Qwen/Qwen3.5-27B/raw/main/README.md): vLLM `vllm serve Qwen/Qwen3.5-27B --port 8000 --tensor-parallel-size 8 --max-model-len 262144 --reasoning-parser qwen3`; SGLang `python -m sglang.launch_server --model-path Qwen/Qwen3.5-27B --port 8000 --tp-size 8 --mem-fraction-static 0.8 --context-length 262144 --reasoning-parser qwen3`; vLLM `--language-model-only` skips the vision encoder (do not use for image tasks). TP 8 is the card's example, not a requirement; single-GPU BF16 launch is **not** shown by the card (Assump, needs H200 qualification). The vLLM recipe page for Qwen3.5 (https://docs.vllm.ai/projects/recipes/en/latest/Qwen/Qwen3.5.html) covers only 397B and 35B-A3B and states no minimum version.

## 2. VLM candidate table (decision 204; selectable by configuration)

All rows: HF metadata read 2026-10-09, gated=False. "Image" = image input stated on model card or runtime table. Structured output is a runtime feature, not a model-card claim, unless stated.

| Candidate (revision) | Licence | Weights / H200 fit | Image | vLLM / SGLang / llama.cpp | Structured output / tools | Label |
|---|---|---|---|---|---|---|
| `Qwen/Qwen3.5-27B` (`fc05daec`) | Apache-2.0 | BF16 55.6 GB; FP8 repo exists | Yes | see section 1 | vLLM `response_format=json_schema` runtime feature (below); card gives tool-call parser `qwen3_coder` | Doc, Meta |
| `Qwen/Qwen3.6-27B` (`6a9e13bd6fc8f0983b9b99948120bc37f49c13e9`) and `-FP8` (`e89b16eb...`) | Apache-2.0 | BF16 27.78B params (15 safetensors); FP8 variant | Yes (pipeline image-text-to-text) | Same architecture class as 3.5, so vLLM row applies; per-release check **unconfirmed** | as above | Meta |
| `Qwen/Qwen3.8-27B` (`1d4bf0f2ff6012fd82039f2fa52739d0dd7c60c0`) and `-FP8` (`017b9c7a...`) | Apache-2.0 | BF16 27.78B params (18 files); GGUF BF16 53.8 GB + `mmproj-Qwen3.8-27B-BF16.gguf` 0.93 GB at `ggml-org/Qwen3.8-27B-GGUF` (`71bc7b62...`) | Yes, images and video | Card: "latest framework versions", no numbers; vLLM recipe, SGLang cookbook linked; llama.cpp GGUF+mmproj provided by ggml-org | Card makes no structured-output claim; thinking on by default, `enable_thinking=False` via `chat_template_kwargs` | Doc, Meta |
| `google/gemma-4-31B-it` (`842da3794eaa0b77d5f08bae87a17459d91ff475`) | Apache-2.0 | Dense 31.27B BF16 (~62.5 GB); `ggml-org/gemma-4-31B-it-GGUF` BF16 61.4 GB + mmproj 1.2 GB | Yes, variable aspect/resolution, token budgets 70-1120/image | vLLM row `Gemma4ForConditionalGeneration` (T+I+V); llama.cpp multimodal.md lists the ggml-org GGUF; SGLang docs page checked lists only Gemma 3, so Gemma 4 on SGLang **unconfirmed**; min versions **unconfirmed** | Card: native structured tool use; no JSON-mode statement | Doc, Meta |
| `google/gemma-4-26B-A4B-it` (`4d7ae4984b7db7de8f8457170b3f1a419ee76d52`) | Apache-2.0 | MoE 25.8B BF16 (~51.6 GB), ~3.8B active | Yes | as Gemma 4 row; `ggml-org/gemma-4-26B-A4B-it-GGUF` listed | as Gemma 4 | Doc, Meta |
| `Qwen/Qwen3.6-35B-A3B` (`995ad96eacd98c81ed38be0c5b274b04031597b0`) and `-FP8` | Apache-2.0 | MoE 35.95B BF16 (~72 GB) | Yes | vLLM row `Qwen3_5MoeForConditionalGeneration` (T+I+V); recipe verified on 8x H200 for its larger sibling only | as Qwen | Meta, Doc |
| `Qwen/Qwen3.5-122B-A10B` (`dc4d348443bc740c68e2d77492492c11606384d5`) | Apache-2.0 | 125.1B BF16 (~250 GB): needs 2+ H200 (TP/EP) or FP8 variant (not checked) | Yes | vLLM row `Qwen3_5MoeForConditionalGeneration` | as Qwen | Meta; multi-GPU fit Assump |
| `Qwen/Qwen3-VL-32B-Instruct` (`0cfaf481...`) | Apache-2.0 | 33.36B BF16 (~66.7 GB) | Yes | vLLM row `Qwen3VLForConditionalGeneration`; SGLang docs list Qwen3-VL | as Qwen | Meta, Doc |
| Excluded | `zai-org/GLM-5.3-Flash` (MIT, 321B params, FP8 mostly): not realistic on one H200, no runtime check done. Llama 4, InternVL, Mistral, Kimi: **not verified, not listed** | | | | | |

Structured output (runtime, https://docs.vllm.ai/en/latest/features/structured_outputs/): vLLM accepts `response_format {"type":"json_schema"}` or `extra_body={"structured_outputs":{"json":...}}`, backends xgrammar/guidance/outlines, on by default in the OpenAI server; `guided_*` fields removed in v0.12.0; the page does not state multimodal behaviour, so JSON-schema validity on image prompts needs a live test (Assump). llama.cpp `docs/multimodal.md` does not mention JSON schema/grammar (https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md); server grammar support is not verified here. Schema validity never proves correctness (project rule).

## 3. FLUX.2 Klein 9B and 9B-KV (user requirement 202h)

| Fact | `black-forest-labs/FLUX.2-klein-9B` | `black-forest-labs/FLUX.2-klein-9b-kv` | Label |
|---|---|---|---|
| Revision | `92196c8e11f7b6cf2b7493e037d8c5345c559216` (2026-02-24) | `a6dfb36eca3a3906eb2fd460795adfb844e5fcce` (2026-03-12) | Meta |
| Gate / licence | gated `auto`; `license: other`, name `flux-non-commercial-license`; gate text "By clicking Agree" FLUX Non-Commercial License + Acceptable Use Policy | same | Meta, Doc |
| Class | `Flux2KleinPipeline`, `is_distilled: true`, Diffusers 0.37.0.dev0, scheduler `FlowMatchEulerDiscreteScheduler`, text encoder `Qwen3ForCausalLM` (36 layers, hidden 4096, BF16), tokenizer `Qwen2TokenizerFast`, transformer `Flux2Transformer2DModel`, VAE `AutoencoderKLFlux2` | `Flux2KleinKVPipeline` in Diffusers docs (KV cache of reference tokens on step 1, reused; default 4 steps); `model_index.json` bytes equal 9B's (446) | Meta, Doc |
| Components (bytes) | transformer 2 shards 18,157,190,880; text_encoder 4 shards 16,381,516,824; VAE 168,120,878; tokenizer dir (tokenizer.json 11.4 MB, vocab, merges, chat_template); plus flat single-file `flux-2-klein-9b.safetensors` 18,157,185,168 | identical component sizes; flat `flux-2-klein-9b-kv.safetensors` 18,157,185,168; `transformer/config.json` 468 B vs 542 B | Meta |
| Tokenizer manifest | Tokenizer files **are** in the official repo (earlier project note said none approved: needs its own manifest) | same | Meta |
| Card claims | 9.08B params, 4 steps, T2I and multi-reference editing in one model, ~29 GB VRAM (RTX 4090+), "Available for non-commercial use" | KV variant: up to 2.5x faster multi-reference editing, ~29 GB, RTX 5090+ (card read through the web page; README via API denied without token) | Doc |
| 4B for comparison | `FLUX.2-klein-4B` `e7b7dc27f91deacad38e78976d1f2b499d76a294`, Apache-2.0, not gated (matches project manifest name) | | Meta |

Licence text (`LICENSE.md` v2.1, read first 9000 B): grant is "solely for your Non-Commercial Purposes"; Non-Commercial Purpose excludes use "for revenue-generating activity", "in direct interactions with or that has impact on end users", or to train/distill models for commercial use; commercial use by companies allowed only for "testing, evaluation, or non-commercial research and development in a non-production environment"; Outputs may be used for any purpose except training competing models; Content Filters or output review required (2.e); redistribution requires licence copy + attribution notice. The remaining sections 4+ were not read. This is a source quotation, not legal advice; a hosted production service plausibly falls outside the grant, so the acknowledgement gate should be strict (Assump).

| Runtime | Klein 9B / 4B | Edit with references | Label |
|---|---|---|---|
| Diffusers | `Flux2KleinPipeline`, `Flux2KleinKVPipeline` (docs/main); Klein added in v0.37.0 (2026-03-05); Klein inpaint pipeline listed in v0.38.0; latest release v0.41.0 (2026-10-06). `image` accepts one or a list of PIL images; no stated reference maximum | Yes (list of images) | Doc |
| vLLM-Omni | Models page lists `Flux2KleinPipeline` for `FLUX.2-klein-4B` and `-9B` (NVIDIA, AMD, Ascend, Intel); registry has `flux2_klein` at v0.30.0 and v0.31.0rc1; no KV pipeline registered; support table: TP, SP, CFG-parallel, HSDP, quantization yes; PP, step execution no | `/v1/images/edits` exists (section 4); klein edit with reference images through it is **not documented**, **unconfirmed** | Doc, Src |
| SGLang Diffusion | `black-forest-labs/FLUX.2-klein-4B/-9B/-base-4B/-base-9B` in the compatibility matrix (https://docs.sglang.io/diffusion/compatibility_matrix.html); `Flux2KleinPipelineConfig` exists in v0.5.21 source; v0.5.21 notes mention Klein QK/RoPE fusion on Hopper. The FLUX cookbook covers FLUX.1/FLUX.2-dev only, no Klein launch command | edit/refs for Klein **unconfirmed** | Doc, Src |
| llama.cpp | not applicable (no Klein support checked) | | Assump |

## 4. Qwen-Image-2.1 and FLUX.2 Klein: service shape on vLLM-Omni and SGLang Diffusion

Qwen-Image-2.1: `Qwen/Qwen-Image-2.1` `d26bb61231c349cf6b7896fa83353113880e1ba3` (2026-09-30). Licence `qwen-research` (Qwen Research License, release 2026-09-20): "FOR NON-COMMERCIAL PURPOSES ONLY", "Non-Commercial shall mean for research or evaluation purposes only", commercial licence by request. Not gated, but **non-commercial**; the project profile pins a different revision `b3179ad...` (N076), so reconcile at manifest time. Components: `QwenImage21Pipeline`, transformer `QwenImage21Transformer2DModel` 14.23 GB (2 shards), text encoder `Qwen3VLForConditionalGeneration` 17.53 GB (4 shards), VAE `AutoencoderKLQwenImage21` 1.35 GB, `processor/` Qwen3VLProcessor; ~33.1 GB total; 7B-parameter visual generation component; card: "up to 10 reference images", masks or circles for local edits; needs `transformers>=5.17` and Diffusers main (v0.41.0 "QwenImage 2.1 pipeline", 2026-10-06). Source: Meta, Doc.

| Question | vLLM-Omni | SGLang Diffusion | Label |
|---|---|---|---|
| Release checked | `v0.30.0` (2026-09-25, Latest), `v0.31.0rc1` (2026-10-06, pre-release) | `v0.5.21` (2026-10-02); vLLM main `v0.31.0` core released 2026-10-05 | Doc |
| Routes in one process | `vllm_omni/entrypoints/openai/api_server.py` at v0.30.0 defines both `POST /v1/images/generations` (`generate_images`) and `POST /v1/images/edits` (`edit_images`) on one router; "Each server instance runs a single model" (`vllm serve <model> --omni`); mismatch of `model` is rejected | Docs: `/v1/images/generations` (JSON) and `/v1/images/edits` (multipart `image[]`) on one `sglang serve`; Qwen-Image-2.1 cookbook shows T2I, 1-reference edit and 2-ordered-reference edit on one server (https://docs.sglang.io/cookbook/diffusion/Qwen-Image/Qwen-Image-2.1) | Src, Doc |
| Qwen-Image-2.1 supported | Models page (latest) lists `QwenImage21Pipeline`, NVIDIA only, "up to 4 condition images" (conflicts with card's 10). But `diffusion/registry.py` at v0.30.0 and v0.31.0rc1 shows no `QwenImage21Pipeline` entry: **unconfirmed whether any tagged release serves it** | Release v0.5.21 note "[Diffusion] model: support qwen-image-2.1" (#39983); matrix lists the checkpoint; H200 single-GPU launch `sglang serve --model-path "Qwen/Qwen-Image-2.1" --host 0.0.0.0 --port 30010 --performance-mode speed` | Doc, Src |
| Klein generations + edits | one server possible by the same router, edit-with-reference **unconfirmed** | matrix lists Klein, no launch recipe, edit **unconfirmed** | Src, Doc |
| Edit request fields | `image`/`image[]`, `url`, `mask_image`, `reference_image`, `n`, `size`, `response_format`, `output_format`, `negative_prompt`, `num_inference_steps`, `guidance_scale`, `true_cfg_scale`, `seed`; image-count cap comes from `_get_max_edit_input_images` (value not shown; `None` = no cap); 400 text "At most M images are supported by this model"; mask and reference images are not counted | `b64_json` or `url`; "Model-specific size, frame count, and reference constraints still apply"; no stated max images or mask field; extras via `extra_body` only if the model declares them | Src, Doc |
| Batching | `max_num_seqs` (default 1 for diffusion) combines compatible concurrent requests in one forward; `request_batch_max_wait_ms` default 0; batch only if shapes, guidance, output counts, LoRA match; FIFO; `--step-execution`/continuous batching supported for Qwen-Image, not FLUX.2-klein ("Step Execution" column) (docs `execution_modes.md`, `diffusion_features.md` at v0.30.0) | none documented on the pages read | Doc |
| Multi-GPU | `--tensor-parallel-size`; sequence parallel (Ulysses, Ring), CFG-parallel, HSDP, VAE-patch-parallel; support matrix lists Qwen-Image family and FLUX.2-klein for TP/SP/CFG/HSDP; Qwen-Image-2.1 row absent from matrix; data-parallel replicas **not documented** | `--num-gpus`, `--tp-size`, `--ulysses-degree`, `--ring-degree` (cookbook); `--sp-degree` for FLUX; `--enable-cfg-parallel` not in 2.1 cookbook; encoder data-parallel/replicate mentioned; request-level DP **unconfirmed** | Doc |

Implication (Assump): replicas per GPU behind the project dispatcher are the safe multi-GPU design for both image models because neither runtime documents request-level data parallelism.

## 5. DINOv3 (H200 candidates)

All `facebook/*`, Hugging Face `gated=manual`, licence name `dinov3-license` (DINOv3 License on Meta AI site; terms not readable without login, so commercial-use terms **unconfirmed**). Transformers classes `DINOv3ViTModel`, `DINOv3ConvNextModel`, `AutoModel` + `AutoImageProcessor` (https://huggingface.co/docs/transformers/main/en/model_doc/dinov3). Files: `model.safetensors`, `config.json`, `preprocessor_config.json`, `LICENSE.md` (7B: 6 shards + index). Meta, Doc.

| Repo | Revision | Params |
|---|---|---|
| `dinov3-vits16-pretrain-lvd1689m` | `114c1379950215c8b35dfcd4e90a5c251dde0d32` | 21.6M |
| `dinov3-vits16plus-pretrain-lvd1689m` | `c93d816fc9e567563bc068f01475bec89cc634a6` | 28.7M |
| `dinov3-vitb16-pretrain-lvd1689m` | `5931719e67bbdb9737e363e781fb0c67687896bc` | 85.7M |
| `dinov3-vitl16-pretrain-lvd1689m` | `ea8dc2863c51be0a264bab82070e3e8836b02d51` | 303.1M |
| `dinov3-vith16plus-pretrain-lvd1689m` | `c807c9eeea853df70aec4069e6f56b28ddc82acc` | 840.6M |
| `dinov3-vit7b16-pretrain-lvd1689m` | `b80367753773648a6793235ab9c65cdbb029506f` | 6.72B (about 13.4 GB BF16, Assump) |
| `dinov3-convnext-large-pretrain-lvd1689m` | `e959efa74c867491dcfe3ec3e4f97382e39025b3` | 196.2M |
| `dinov3-vitl16-pretrain-sat493m` (satellite, not natural images) | `f692fa42da72c6797b67cd73494a168d1120d3ee` | 303.1M |

H200 selection is a quality question, not fit: all fit trivially; for natural-image retrieval the LVD-1689M set (ViT-L/H+/7B) is the candidate range, quality winner not established. A manual access approval is required before any download.

## Open items and blockers

- vLLM-Omni release that serves `Qwen/Qwen-Image-2.1`: docs say yes, registry at v0.30.0/v0.31.0rc1 says no. Needs a source check of the exact pinned tag or a live start (H200).
- Klein 9B edit with ordered references through vLLM-Omni `/v1/images/edits` or SGLang is undocumented; `Flux2KleinKV` has no vLLM-Omni/SGLang registration. Diffusers is the only documented path for KV and for references lists.
- Reference cap conflict for Qwen-Image-2.1: card 10, vLLM-Omni docs 4, SGLang cookbook shows 2. Qualify each endpoint at its own cap (project rule); about 10 is not proven on any runtime.
- Qwen-Image-2.1 licence is non-commercial research only and 9B/9b-kv is FLUX non-commercial; neither is Apache. Project acknowledgement gate currently exists for FLUX 9B only (N076); Qwen-Image-2.1 needs the same decision from the user.
- Revision pins: record the project's pinned shas against the heads in this note before manifests; Qwen-Image-2.1 head differs from `b3179ad...`.
- Exact first llama.cpp build for Qwen3.5 (ancestry not verified), vLLM `v0.16.0` inclusion, Gemma 4 minimum versions on vLLM/SGLang/llama.cpp, SGLang 0.5.x before 0.5.9: unverified.
- Single-GPU BF16 27B launch flags and JSON-schema behaviour on image prompts: not documented, need H200 live evidence.
- DINOv3 licence terms unreadable without gated access.
- Evidence limits: no live run; GitHub REST rate limit hit; WebFetch summaries of docs pages are model-extracted, so quoted flags should be re-read at the pinned tag before manifest use.
