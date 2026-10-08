# N060: EmbeddingGemma 2 as a second, selectable embedding backend

- **ID:** N060. **Owner:** delegated researcher (Claude Sonnet 5.5), work package E1 of user decision 160, branch `r3-embedding-gemma2-20261007` (base `c66c165`). **Created:** 2026-10-07; every source below was accessed that day.
- **Status:** original research complete (2026-10-07), with an E3 evidence update (2026-10-08). The original research installed/downloaded/executed no model and inspected no credentials. Sections 1-13 retain that dated research/proposal context; they are not a current implementation inventory. Existing run `runs/r3-e3/20261008T084754.079726Z` now records text retrieval, latency, memory and closure as `gpu_live`, `performance` and `quality_review`; see the [comparison report](../../tasks/R3_E3_EMBEDDING_COMPARISON_REPORT.md). This update reads immutable evidence only. Text-to-image remains `not_run` because A4 rendered references are absent; no default switch is accepted.
- **Feeds:** E2 (backend, venv and wire implementation), E3 (live comparison), and the A2/A4 knowledge-side threshold set ([N059](N059-retrieval-calibration-and-evaluation.md), which lives on branch `r3-auto-retrieval-20261006` and is not on `main` yet).
- **Evidence classes:**
  - `documented`: official card, docs, PyPI metadata or repository file, read raw (fetched to a file with `curl` and read, or HTML with markup stripped by me);
  - `source-verified`: library or repository source read at a stated tag or commit, or this repository's code at a stated path, or the zip central directory of a PyPI wheel;
  - `computed`: calculated here from the read data (PowerShell, no installs);
  - `assumption`: my inference, to be tested. Nothing here is a user requirement; user decision 160 is quoted only from `tasks/STATUS.md`.
  - No `summary` source (WebFetch) was used. Every cited fact comes from a raw read.

## 1. Questions and short answers

| # | Question | Short answer | Class |
|---|---|---|---|
| 1 | Exact revision and files | `google/embeddinggemma-2` at commit `914f7f89142e33e77833254d9c9b90c3cef7303b` (2026-10-06 15:29 UTC, one squashed commit). 15 files, 1,525,810,123 bytes; one 1,488,915,288-byte `model.safetensors` (LFS sha256 `197a3296...`). Section 2. | documented, computed |
| 2 | transformers | `embedding_gemma2` is **first shipped in transformers 5.19.0** (PyPI, 2026-10-06 16:38 UTC). 5.18.0 (2026-09-30) does not contain it, so the config's `5.18.0.dev0` is a development label. Introducing commit on `main`: `92cd495f2720c064bc78eb2d93e28704c5bce51f`; tag `v5.19.0` = commit `c4c4605f961877852b89b97478536bb3a26b6fd1`. Pin `transformers==5.19.0`; no Git pin is needed. | source-verified |
| 2b | Text+image without audio | `AutoModel.from_pretrained(path, audio_config=None)` or `config.audio_config = None` leaves the audio tower unbuilt, and the checkpoint's audio keys are on an ignore-on-load list. Verified in source; not executed. | source-verified |
| 3 | sentence-transformers | The model's own metadata requires `>=6.1.0` (released 2026-09-18). It needs `transformers>=5,<6`, `torch>=2.2`, `huggingface-hub>=1.3,<2`, plus scikit-learn and scipy. **Recommendation: do not use it at run time.** Use plain transformers plus our own masked mean pooling, slice and L2 normalisation, and use sentence-transformers 6.1.0 only as a test-time parity oracle. | documented, source-verified |
| 4 | torch and CUDA | Reuse the main `.venv` build: `torch==2.14.0+cu130` and `torchvision==0.29.0+cu130` (both have win_amd64 and manylinux x86_64 cp312 wheels on the PyTorch cu130 index). bf16 default, fp32 allowed, **fp16 forbidden** (NaN). RTX 5070 Laptop (compute capability 12.0, 8,151 MiB, driver 616.92) supports native bf16. H200 driver support for CUDA 13.0 is unconfirmed. | documented, source-verified, assumption (H200) |
| 5 | Wire | Neither vLLM v0.31.0 nor SGLang v0.5.21 contains an EmbeddingGemma 2 model implementation, so neither can serve it today (only embeddinggemma-300m). Wire recommendation: keep the current OpenAI `input` string or string-list path unchanged, and add the **vLLM chat-style `messages` request** (content parts `text` and `image_url` with `data:` URIs only) for images, plus `encoding_format: base64`. Section 6. | source-verified |
| 6 | Prefixes | Gemma prompts are fixed strings in the artifact (`task: search result \| query: ` and `title: none \| text: `). Our Qwen path renders `Instruct: {instruction}\nQuery:{query}` for queries only. The A2 digest must gain explicit prompt, dtype, backend-family and truncation fields. Section 7. | documented, source-verified |
| 7 | MRL | Serve exactly one configured dimension (default 768; 512, 256 and 128 are valid values). Slice, then renormalise in float32. A request `dimensions` other than the served one stays a 400. Mixed dimensions in one index are already refused by the snapshot code. Section 8. | documented, source-verified |
| 8 | Resources | Weights for text+image in bf16 are 877,520,944 bytes (0.817 GiB); text only 542,005,296 bytes. Audio weights (611,223,040 bytes) stay on disk and are not loaded. Activations are small; a measurement is needed in E3. Section 9. | computed, assumption |
| 9 | E3 method | The labelled synthetic set exists only as a specification (N059 section 9.2: 48 records, 296 queries); nothing is built on `main`. E3 depends on A4 or builds the text-only part. Section 10. | source-verified |
| 10 | License | Apache-2.0 (card header and the linked license page) and the model card requires adherence to the Gemma Prohibited Use Policy. Section 11. | documented |

## 2. Model identity and files (question 1)

Sources, all read raw on 2026-10-07:

- Model API: `https://huggingface.co/api/models/google/embeddinggemma-2` (`sha` field), tree `https://huggingface.co/api/models/google/embeddinggemma-2/tree/main?recursive=true`, commits `.../commits/main`, refs `.../refs`.
- Small files: `https://huggingface.co/google/embeddinggemma-2/raw/914f7f89142e33e77833254d9c9b90c3cef7303b/<file>`.
- Safetensors header (8-byte length plus 171,296-byte JSON, read with an HTTP range request, nothing else of the 1.49 GB file): `https://huggingface.co/google/embeddinggemma-2/resolve/914f7f89142e33e77833254d9c9b90c3cef7303b/model.safetensors`.

The repository has one commit on `main`, `914f7f89142e33e77833254d9c9b90c3cef7303b` ("Super-squash branch 'main' using huggingface_hub", 2026-10-06T15:29:23Z); no tags, no other branches. A later squash would change the sha, so E2 must pin the commit, not `main` (documented).

| File | Bytes | SHA-256 | Source of the hash |
|---|---|---|---|
| `model.safetensors` | 1,488,915,288 | `197a32965d4b1105faf060417baa899e193fb73cd401f42ec9295234d5553d79` | HF tree LFS `oid` |
| `tokenizer.json` | 32,170,510 | `4d777ef5bdc1aa36227abdfb77c3e49e7b9c892d16e1b6bda41c393504828be4` | HF tree LFS `oid` |
| `tokenizer.model` | 4,689,013 | `e594c8a90eb08d8bda498ff4747977dc827ae0c3c56b5c0d41a605a22d02ef03` | HF tree LFS `oid` |
| `README.md` | 21,730 | `b677a0ee2818c36f091b65fd3d9b4baea9f04d53b02b49cae916c74bf9682037` | computed from raw read |
| `config.json` | 4,455 | `b8f1e9931b57fbc054acdb445c41765d55b0074c58d145fa82839941ad1b5bb3` | computed |
| `config_sentence_transformers.json` | 1,565 | `031e56a498d33c349ab489a21885bcfe25b4fcba841149dc99e1e90d4a7c28f5` | computed |
| `sentence_bert_config.json` | 747 | `b1bcd9f2dce3ae863b359e87d0710b5dbc3314a59ecb4e2f97c7778fc8e4b228` | computed |
| `modules.json` | 413 | `3d02572a0455b832de67fb8e63a54981bc7e8b46e337c95e917bd8122a533bfd` | computed |
| `1_Pooling/config.json` | 90 | `8759bdf7c77efc7df7723f64856a593c8943b71ee38baf2a88771fbaf78438f9` | computed |
| `2_Normalize/config.json` | 97 | `cdb09dfca347a56aa2d691744e38d5ad3c7cbc2834e7181272b9a15328b82524` | computed |
| `processor_config.json` | 1,788 | `168f6a08522f3ce5dea596d94d003af2fd691742d4f41fe1f9d8cce76bfbf69c` | computed |
| `preprocessor_config.json` | 511 | `ea2ae257e901064abdd98dceb19f2b0da06af600bed15e0f99f5c85c37ee9d78` | computed |
| `chat_template.jinja` | 1,016 | `4b852efc0b9960283e735363331e6f325b33bc74bdbaa076f595bc4e9b94d85e` | computed |
| `tokenizer_config.json` | 1,599 | `17bd5d6e9364ca49a534e1502076593317c298d4a663623091ed45388f004874` | computed |
| `.gitattributes` | 1,301 | not hashed | not needed at run time |

The 14 files other than `.gitattributes` total 1,525,808,822 bytes (computed). The raw reads had the same byte counts as the HF tree sizes, so no line-ending rewrite happened. There are no Python files in the repository, so `trust_remote_code=False` is sufficient (documented: file list).

Contents that matter (all `documented`, raw files at the revision above):

- `config.json`: `architectures: ["EmbeddingGemma2Model"]`, `model_type: embedding_gemma2`, `transformers_version: 5.18.0.dev0`, `dtype: bfloat16`. `text_config` (`embedding_gemma2_text`): hidden size 512, 24 layers, 4 heads, 2 KV heads, `embedding_dim: 768`, `sliding_window: 512`, `max_position_embeddings: 262144`, vocab 262,144. `vision_config` (`gemma4_vision`): hidden 768, 16 layers, patch 16, pooling kernel 3, `default_output_length: 280`. `audio_config` (`gemma4_audio`): 12 layers, hidden 1024. `vision_soft_tokens_per_image: 280`.
- The model card says "Sliding Window 1024 tokens" while `config.json` says `sliding_window: 512`. The transformers config docstring resolves it: the value is an inclusive radius of a bidirectional window, half of the 1024-wide window (source-verified, `configuration_embedding_gemma2.py` at `v5.19.0`).
- `modules.json`: three modules: `sentence_transformers.base.modules.transformer.Transformer`, `.../pooling.Pooling` (`1_Pooling`), `.../normalize.Normalize` (`2_Normalize`).
- `1_Pooling/config.json`: `{"embedding_dimension": 768, "pooling_mode": "mean", "include_prompt": true}`. `2_Normalize/config.json`: input and output name `sentence_embedding`.
- `config_sentence_transformers.json` (written by sentence-transformers 6.1.0, torch 2.14.0+cu130, transformers 5.18.0.dev0): `similarity_fn_name: cosine`, `default_prompt_name: null`, and a `requirements` block that says `sentence-transformers>=6.1.0` because older versions ignore the order of multimodal dict inputs and cannot put several images or texts into one embedding. The `prompts` map:

  | Prompt name | String (trailing space is part of the string) |
  |---|---|
  | `SearchQuery`, `Retrieval`, `Retrieval-query`, `query`, `BitextMining`, `Reranking` | `task: search result \| query: ` |
  | `Document`, `Retrieval-document`, `document` | `title: none \| text: ` |
  | `QuestionAnswering` | `task: question answering \| query: ` |
  | `FactChecking` | `task: fact checking \| query: ` |
  | `CodeRetrieval`, `InstructionRetrieval` | `task: code retrieval \| query: ` |
  | `Classification`, `MultilabelClassification` | `task: classification \| query: ` |
  | `Clustering` | `task: clustering \| query: ` |
  | `STS`, `SentenceSimilarity`, `PairClassification`, `Summarization` | `task: sentence similarity \| query: ` |

- `sentence_bert_config.json`: `transformer_task: feature-extraction`; every modality (text, image, audio, video, message) uses `forward` and reads `last_hidden_state`; `module_output_name: token_embeddings`. There is no `max_seq_length` field; the card gives an 8,192-token context.
- `processor_config.json`: `processor_class: EmbeddingGemma2Processor`; image processor `Gemma4ImageProcessor` (`image_seq_length: 280`, `max_soft_tokens: 280`, `patch_size: 16`, `pooling_kernel_size: 3`, bicubic resample `3`, `do_normalize: false`, rescale 1/255); a video processor and a `Gemma4AudioFeatureExtractor` section. `preprocessor_config.json` is only the audio feature extractor.
- `tokenizer_config.json`: `GemmaTokenizer`, `backend: tokenizers`, special tokens including `<|image|>`, `<|audio|>`, `<|video|>`, `<bos>`, `<eos>`, `<pad>`; `padding_side: right`; `processor_class: EmbeddingGemma2Processor`.
- `chat_template.jinja`: concatenates system then other messages; text parts are copied; an `image`, `video` or `audio` item is replaced by `<|image|>`, `<|video|>` or `<|audio|>` unless the text already holds manual placeholders. It never adds a role header, generation prompt or prefix.

**Parameter inventory** (computed from the safetensors header; every tensor is BF16; the sum of tensor bytes plus 8 plus the 171,296-byte header equals the 1,488,915,288-byte file exactly):

| Component | Tensors | Parameters | Bytes |
|---|---|---|---|
| `language_model.embed_tokens` (262,144 x 512) | 1 | 134,217,728 | 268,435,456 |
| `language_model` other (24 layers, PLE, `embedding_projection`) | 412 | 136,784,920 | 273,569,840 |
| `vision_tower` | 210 | 167,364,608 | 334,729,216 |
| `embed_vision` | 1 | 393,216 | 786,432 |
| `audio_tower` | 751 | 304,825,088 | 609,650,176 |
| `embed_audio` | 1 | 786,432 | 1,572,864 |
| **Text only** | 413 | 271,002,648 | 542,005,296 |
| **Text + image** | 624 | 438,760,472 | 877,520,944 |
| **All** | 1,376 | 744,371,992 | 1,488,743,984 |

The HF API reports `safetensors.total: 744371512`, 480 fewer than my sum; the cause is unexplained and immaterial (the file size matches my sum).

## 3. transformers (question 2)

Sources: PyPI JSON `https://pypi.org/pypi/transformers/json`; GitHub contents API and raw files of `huggingface/transformers` at tags `v5.17.0`, `v5.18.0`, `v5.19.0`; the central directory of the PyPI 5.18.0 and 5.19.0 wheels (last 1.5 MB read with an HTTP range request; filenames are stored uncompressed there).

- **Release state** (PyPI): 5.17.0 on 2026-09-09, 5.18.0 on 2026-09-30, 5.19.0 on 2026-10-06 16:38 UTC (latest). 5.19.0 wheel sha256 `afcd2dd5f603ed28c1e1fcb00a338ccbb4ef5f878ed289635df8b58187afb518`, sdist `87f38dd25e4521151b97e94520ac457f44a0ae8a8358a5b112daff6c64a822d6`. 5.18.0 wheel sha256 `d79e5a515a572ee3deb33eb0d578be47d91e70c75d54cf21bf6eede6edef14a9`. Python `>=3.10`. (documented)
- **Where the model first appears** (source-verified): `src/transformers/models/embedding_gemma2/` returns `Not Found` at `v5.17.0` and `v5.18.0` and holds `__init__.py`, `configuration_embedding_gemma2.py`, `modeling_embedding_gemma2.py`, `modular_embedding_gemma2.py`, `processing_embedding_gemma2.py`, `video_processing_embedding_gemma2.py` at `v5.19.0`. The wheel central directory agrees: 6 `embedding_gemma2` entries in the 5.19.0 wheel, 0 in the 5.18.0 wheel. The only commit on `main` that touches the directory is `92cd495f2720c064bc78eb2d93e28704c5bce51f` (PR #49364, 2026-10-06T16:17:31Z); the tag `v5.19.0` is an annotated tag pointing at commit `c4c4605f961877852b89b97478536bb3a26b6fd1` one minute later.
- **Consequence:** a Git commit pin is unnecessary and should not be used. Pin `transformers==5.19.0` exactly. 5.19.0 is one day old, so later patch releases may change behaviour; the pin protects us.
- **Auto mapping** (source-verified, `auto/modeling_auto.py` at `v5.19.0`): `("embedding_gemma2", "EmbeddingGemma2Model")` and `("embedding_gemma2_text", "EmbeddingGemma2TextModel")`; image processor mapping `("embedding_gemma2", {"pil": "Gemma4ImageProcessorPil", "torchvision": "Gemma4ImageProcessor"})`. I found no `embedding_gemma2` entry in `auto/processing_auto.py`; `AutoProcessor` then resolves the class from `processor_class` in `processor_config.json` (the code path exists; not executed). A string search of `auto/configuration_auto.py` found no `embedding_gemma2` text either, so config resolution probably runs through another mechanism. Both must be shown by an import-and-load smoke test in the new venv (section 14). Treat the Auto-class loading as unconfirmed until then.
- **Classes** (source-verified): `EmbeddingGemma2Config`, `EmbeddingGemma2TextConfig`, `EmbeddingGemma2Model`, `EmbeddingGemma2TextModel`, `EmbeddingGemma2PreTrainedModel`, `EmbeddingGemma2Processor`, `EmbeddingGemma2VideoProcessor`.
- **Forward and pooling** (source-verified, `modeling_embedding_gemma2.py`): `EmbeddingGemma2Model.forward(input_ids, pixel_values, pixel_values_videos, input_features, attention_mask, input_features_mask, position_ids, inputs_embeds, image_position_ids, video_position_ids, num_frames_per_video, **kwargs)` returns `EmbeddingGemma2ModelOutput` whose `last_hidden_state` is the **already projected 768-d per-token tensor** (the text backbone owns the bias-free 512 to 768 `embedding_projection`; the code comment says projecting per token equals projecting after mean pooling). The model does **not** pool or normalise; the class docstring says it is "intended to be wrapped by SentenceTransformers' mean pooling and normalization". Attention is bidirectional (`create_bidirectional_mask`, `create_bidirectional_sliding_window_mask`). `_supports_sdpa`, `_supports_flash_attn` and `_supports_flex_attn` are `True`.
- **Images:** the model replaces image placeholder tokens by vision-tower features (`get_image_features`, then `masked_scatter`). The processor expands each `<|image|>` to `boi + <|image|> * num_soft_tokens + eoi` (`replace_image_token`), where the count follows the aspect-preserving resize, at most `max_soft_tokens`. The image processor accepts `max_soft_tokens` only from `(70, 140, 280, 560, 1120)` (source-verified, `gemma4/image_processing_gemma4.py`). With `text=None`, the processor builds the text from the media tokens, so an image-only input needs no text.
- **Text+image without audio** (source-verified): `EmbeddingGemma2Config.__post_init__` logs "audio_config is None. EmbeddingGemma2Model.audio_tower will not be initialized.", and the model builds `audio_tower` and `embed_audio` only when `config.audio_config is not None`. `PreTrainedConfig.from_dict` applies each keyword argument that matches an existing attribute with `setattr` (read at `v5.19.0`, `configuration_utils.py`), so `from_pretrained(path, audio_config=None)` sets it to `None`. `_keys_to_ignore_on_load_unexpected` lists `vision_tower`, `embed_vision`, `audio_tower` and `embed_audio`, so the 611 MB of audio weights in the file are skipped without error. This matches the card's `config_kwargs` table (`{"audio_config": None}` is "Text and image", 440M). Not executed.
- **Dependencies of the processor** (source-verified): `EmbeddingGemma2Processor` carries `@requires(backends=("vision",))`; the default image processor `Gemma4ImageProcessor` imports `torchvision.transforms.v2` at module level (a PIL backend, `Gemma4ImageProcessorPil`, also exists and needs only Pillow); the video processor uses `is_torchvision_available`; `Gemma4AudioFeatureExtractor` imports numpy and `audio_utils` only. The transformers extras are `vision = torchvision + Pillow (>=10.0.1, <=15.0)`; no `timm` is needed by this model (`timm` appears only in the unrelated `timm` extra). Core requirements of 5.19.0: `huggingface-hub>=1.31.0,<3`, `tokenizers>=0.23.1,<0.24`, `safetensors>=0.8.0`, `numpy>=1.17`, `packaging`, `pyyaml`, `regex>=2025.10.22`, `typer`, `tqdm`; `torch>=2.5` and `accelerate>=1.1.0` through the `torch` extra. All already match `requirements.txt` pins (`huggingface-hub==1.32.0`, `tokenizers==0.23.2`, `Pillow==12.3.0`) and `requirements-knowledge-embedding.txt` (`accelerate==1.15.0`, `safetensors==0.8.0`).
- **Loading the processor instantiates the video processor and audio feature extractor too.** If that proves wasteful or fragile in the venv, E2 can load `AutoTokenizer` plus the image processor separately and apply the same placeholder expansion by hand. That path would duplicate library logic, so prefer the processor and verify it (section 14).
- **Unknown:** the processor may return extra keys (for example token-type ids) that the model's `forward` passes to the language model through `**kwargs`. sentence-transformers filters forward arguments (`_FORWARD_SAFETY_NET_KEYS` in its `Transformer` module); the Qwen backend here passes the whole batch with `model(**batch)`. E2 must filter the batch to the keys the forward signature accepts and fail closed otherwise (section 14).

## 4. sentence-transformers and the build-or-reuse decision (question 3)

Sources: PyPI JSON `https://pypi.org/pypi/sentence-transformers/json`; raw `sentence_transformers/sentence_transformer/model.py`, `base/modules/transformer.py` and `sentence_transformer/modules/pooling.py` at tag `v6.1.0` (commit `b0bf39968ba461c34b29372144794eff1be06f6d`).

- **Version:** the model's own `config_sentence_transformers.json` requires `>=6.1.0` (documented). PyPI latest is 6.1.0 (2026-09-18; wheel sha256 `eb8122f4d180f552eda26dc3d77e84e8c11dc2b1d456a406b9f24abb70ceeadd`). 6.0.1 is the prior release.
- **API at 6.1.0** (source-verified): `SentenceTransformer(..., model_kwargs, processor_kwargs, config_kwargs, truncate_dim, default_prompt_name, backend, ...)`; `encode(inputs, prompt_name=None, prompt=None, batch_size=32, output_value="sentence_embedding", precision="float32", convert_to_numpy=True, convert_to_tensor=False, device=None, normalize_embeddings=False, truncate_dim=None, pool=None, chunk_size=None, **kwargs)`, where `inputs` may be strings or multimodal dicts. `config_kwargs` is passed to `AutoConfig.from_pretrained`; `Pooling` supports `mean` with `include_prompt` (default `True`). I did not read the order in which `truncate_dim` and normalisation are applied inside `encode`; the card says to slice and renormalise, and E2 should follow the card.
- **Requirements** (PyPI `requires_dist`): `transformers>=5.0.0,<6.0.0`, `tokenizers>=0.19`, `huggingface-hub>=1.3.0,<2.0.0`, `torch>=2.2`, `numpy>=1.24.0`, `scikit-learn>=1.1.0`, `scipy>=1.0.0`, `typing_extensions>=4.10.0`, `tqdm>=4.0.0`; extras `image = transformers[vision]`, `audio = transformers[audio]`, `video = transformers[video]`.
- **Decision (assumption, my recommendation):** implement the backend on **plain transformers plus our own pooling**, and keep sentence-transformers out of runtime requirements.
  - **For plain transformers:** the pooling is four operations (masked mean over all non-padding tokens including the prompt, optional slice, float32 L2 normalisation, finite and unit-norm validation that `_validate_vectors` already performs for Qwen). It matches the existing Qwen backend structure (own executor thread, lifecycle, `_release_runtime_allocations`, resource admission, GPU lease), which sentence-transformers' own device and multi-process handling would bypass. It avoids scikit-learn and scipy and a three-week-old orchestration layer that would own tokenization, prompts and batching.
  - **Against:** the multimodal placeholder handling and forward-argument filtering would be ours to get right.
  - **Mitigation:** an E2 parity test that compares our vectors with `SentenceTransformer("<local snapshot>", prompts per card)` on the same inputs (text with `SearchQuery` and `Document`, an image, and 128/256/512 truncation), accepting a documented tolerance (suggest cosine at least 0.999 between the two in bf16, and 1e-5 in fp32 on CPU). The oracle lives only in a dev requirements file for the new venv, never in the runtime profile.

## 5. torch, CUDA and the separate venv (question 4)

- **Main `.venv`** (read with its interpreter on 2026-10-07): Python 3.12.10, `torch 2.14.0+cu130` (CUDA 13.0), `transformers 5.17.0`, `torchvision 0.29.0+cu130`, `Pillow 12.3.0`, `accelerate 1.15.0`, `safetensors 0.8.0`, `tokenizers 0.23.2`, `huggingface_hub 1.32.0`, `numpy 2.5.3`, `fastapi 0.141.1`, `uvicorn 0.52.4`, `openai 3.13.0`, `pydantic 2.13.5`.
- **Hardware** (`nvidia-smi`, read-only): NVIDIA GeForce RTX 5070 Laptop GPU, 8,151 MiB total, 0 MiB used, driver 616.92, compute capability 12.0. Native bf16 holds on compute capability 8.0 and above (documented general fact, assumption for this exact driver; N015 recorded a passing Qwen run on this GPU with the same torch build).
- **Recommended pins for the new venv** (PyPI/PyTorch index metadata): `torch==2.14.0+cu130` and `torchvision==0.29.0+cu130` from `https://download.pytorch.org/whl/cu130/`, which lists cp312 wheels for `win_amd64` and `manylinux_2_28_x86_64` (and aarch64). Newer PyPI releases exist (`torch 2.14.1`, `torchvision 0.29.1`); use the exact build that is already qualified on this machine, not the newest. `torchvision` requires `torch>=2.14.0` (PyPI metadata). `transformers 5.19.0` needs only `torch>=2.5`.
- **bf16 and fp16** (documented, model card section "Numerical Precision"): run in `bfloat16` or `float32`; do not use `float16`, whose range is exceeded and which returns NaN or silently degraded embeddings. The existing `ManagedEmbeddingSettings.dtype` allows `float16` (Qwen runs in fp16 in the shipped profile), so the Gemma family must reject it in validation, and `_validate_vectors` (finite and unit norm) remains the last defence.
- **Linux/H200:** the same `+cu130` wheel set exists for manylinux x86_64; whether the H200 host driver supports CUDA 13.0 is not confirmed here (assumption). Native bf16 on Hopper is expected. Record the driver in the E3/H200 evidence.
- **Why a separate venv:** the main `.venv` pins `transformers==5.17.0` (`requirements-knowledge-embedding.txt`, a runtime check in `qwen_embedding_backend.py:40`), and 5.17.0 has no `embedding_gemma2` (source-verified above). Upgrading the shared environment would change the pin that the Qwen and other qualified routes bind. Decision 160a keeps the main `.venv` untouched.

## 6. OpenAI-compatible multimodal embeddings wire (question 5)

### 6.1 vLLM (documented and source-verified; `vllm-project/vllm` tag `v0.31.0`, commit `db9527a46873454610df6dbedf79a36d6bf1a7f6`, released 2026-10-05)

Files read raw: `vllm/entrypoints/pooling/embed/{protocol,serving,api_router,io_processor}.py`, `vllm/entrypoints/pooling/base/protocol.py`, `vllm/utils/serial_utils.py`, `docs/models/pooling_models/embed.md`, `docs/models/supported_models.md`, `examples/pooling/embed/vision_embedding_online.py`.

- **Routes:** `POST /v1/embeddings` (OpenAI) and `POST /v2/embed` (Cohere v2). Only the first matters here.
- **Request shapes on `/v1/embeddings`** (`protocol.py`): a union of
  - `EmbeddingCompletionRequest`: `input` as `str`, `list[str]`, `list[int]` or `list[list[int]]`, `add_special_tokens` (default `true`);
  - `EmbeddingChatRequest` and `EmbeddingChatInputRequest`: one conversation in `messages` (or in `input` when it is a list of role-bearing messages), `ChatCompletionMessageParam` schema;
  - `EmbeddingBatchChatRequest` and `EmbeddingBatchChatInputRequest`: `messages` (or `input`) as a list of conversations, one embedding per conversation.
  - Common fields: `model`, `user`, `encoding_format` in `float | base64 | bytes | bytes_only` (default `float`), `embed_dtype` (`float32 | float16 | bfloat16 | fp8_e4m3 | fp8_e5m2`, default `float32`), `endianness` (`native | big | little`), `dimensions` (int), `use_activation`, `truncate_prompt_tokens` (int, at least -1), `truncation_side`, `padding` (`max_length | do_not_pad`), `priority`, `request_id`, `cache_salt`, `mm_processor_kwargs`.
  - Chat-only extras: `add_generation_prompt` (default `false`), `continue_final_message`, `add_special_tokens` (default `false`), `chat_template`, `chat_template_kwargs`, `media_io_kwargs`.
  - The legacy field `normalize` is rejected with a `VLLMValidationError` pointing to `use_activation`.
- **Multimodal usage** (docs): the model needs a chat template; multimodal inputs are passed as `messages` with content parts such as `{"type": "image_url", "image_url": {"url": ...}}` and `{"type": "text", "text": ...}`. The example client posts `{"messages": ..., "model": ..., "encoding_format": ...}` to `/embeddings` through the OpenAI client's low-level `post`. The accepted URL forms (http, data URI, local file) were not read here; my design accepts only `data:` URIs.
- **Response** (`EmbeddingResponse`): `{"id": "embd-<uuid>", "object": "list", "created": <unix>, "model": ..., "data": [{"index": i, "object": "embedding", "embedding": [float...] | "<base64>"}], "usage": {...}}`. `bytes` and `bytes_only` stream binary bodies.
- **`dimensions` (MRL):** documented behaviour: vLLM returns HTTP 400 when a request changes the output dimension of a model that does not declare Matryoshka support (the doc quotes `{"object":"error","message":"Model \"BAAI/bge-m3\" does not support matryoshka representation, ...","type":"BadRequestError","param":null,"code":400}`); a model qualifies through `is_matryoshka` or `matryoshka_dimensions` in its config or `--hf-overrides`.
- **Error shape:** vLLM uses `{"object":"error","message":...,"type":...,"param":...,"code":<http status>}`; this project's servers use the OpenAI shape `{"error":{"message","type","code"}}` (`embedding_server.py:473-477`). I recommend keeping the project's shape: a client written against either server reads the HTTP status first.
- **EmbeddingGemma 2 support:** `docs/models/supported_models.md` lists `google/embeddinggemma-300m` (`Gemma3TextModel`) and `BAAI/bge-multilingual-gemma2`; the repository tree contains no file whose name matches `embedding_gemma` or `EmbeddingGemma`. So v0.31.0 has **no documented EmbeddingGemma 2 implementation**. Whether vLLM's generic Transformers fallback could run it is unconfirmed and out of scope.

### 6.2 SGLang (source-verified; `sgl-project/sglang` tag `v0.5.21`, tag object `7337b27853377544a322fd4390df332d8ca7d8cb`, released 2026-10-01)

Files read raw: `python/sglang/srt/entrypoints/openai/{protocol,serving_embedding}.py`, `docs/cookbook/autoregressive/Google/EmbeddingGemma.mdx`, `docs/docs/basic_usage/openai_api_embeddings.mdx`.

- **Request** (`EmbeddingRequest`): `input` as `str`, `list[str]`, `list[int]`, `list[list[int]]` or `list[MultimodalEmbeddingInput]`, where `MultimodalEmbeddingInput` is `{"text": str|null, "image": str|null, "video": str|null}`; plus `model`, `encoding_format` (`float` or `base64` only, anything else is a 400 string error), `dimensions`, `user`, and SGLang extras `rid`, `priority`, `lora_path`, `embed_override_token_id`, `embed_overrides`.
- **Multimodal rendering:** with a registered conversation template it builds prompts through `generate_embedding_convs`; otherwise, if the tokenizer has a chat template, it renders each item as one user message with `image_url`, `video_url` and `text` parts; otherwise it uses the raw text (or the literal `"padding"` for a missing text).
- **Response:** `EmbeddingObject {embedding: list[float] | str, index, object: "embedding"}` inside `EmbeddingResponse`.
- **Validation:** empty or whitespace-only strings and wrong element types return a 400 with a short message; `dimensions` is forwarded to the engine (its Matryoshka handling was not read).
- **EmbeddingGemma 2 support:** the cookbook covers only `google/embeddinggemma-300m`; the model directory has Gemma 1, 2, 3, 3n and 4 files and nothing named `embedding_gemma2`. So v0.5.21 has **no EmbeddingGemma 2 implementation** either.

### 6.3 What our `/v1/embeddings` accepts today (source-verified, `src/image_correction/embedding_server.py` at `c66c165`)

- `EmbeddingHttpRequest` (strict, `extra="forbid"`): `input: str | list[str]`, `model` (1 to 256 characters, must equal the served model, else 400 `model_not_supported`), `encoding_format: "float"` only, `dimensions` (int 1 to 65,536, must equal the served dimension, else 400 `dimensions_not_supported`).
- Header `X-Image-Correction-Input-Kind` with `query-v1` or `document-v1` (else 400 `input_kind_not_supported`); absent means the configured `default_input_kind`; the response echoes the kind.
- Response: `{"object":"list","model","data":[{"object":"embedding","index","embedding":[...]}],"usage":{"prompt_tokens","total_tokens"}}` with no `id` or `created`; usage is required (502 `usage_unavailable` if the backend gives no token count).
- Errors: 400 `invalid_request` (validation), 413 `request_too_large`, 502 `response_too_large` and `usage_unavailable`, 503 `service_busy` and the managed overload and cleanup codes, 504 `request_timeout` and `managed_embedding_timeout`.
- **Consequences:** a `messages` body is rejected today (400 `invalid_request`); `encoding_format: base64` is rejected. The stock OpenAI Python client sends `encoding_format="base64"` whenever the caller leaves it unset (read in the installed `openai 3.13.0`, `resources/embeddings.py:110`), so a stock client would fail against our server; our own client always sends `float`.

### 6.4 Recommended wire for our server (assumption, my recommendation)

Follow **vLLM's request grammar** and keep the project's error shape.

1. Keep the current `input` string or string-list path byte-for-byte for the Qwen text path and for Gemma text. Backward compatible: no existing request changes meaning.
2. Add `messages` (vLLM chat-embedding form): `messages: [{"role": "user", "content": <str> | [part, ...]}]` for one embedding, and a list of such lists for a batch (vLLM `EmbeddingBatchChatRequest`). Allowed parts: `{"type": "text", "text": str}` and `{"type": "image_url", "image_url": {"url": "data:image/<png|jpeg|webp>;base64,..."}}`. Reject (HTTP 400, new code `modality_not_supported`) `video_url`, `input_audio`/`audio_url` and any unknown part type, per decision 160c. Reject non-`data:` URLs (no remote fetching, no local paths: a server-side request forgery and file-read boundary, and the project rule that services reach each other only through versioned protocols).
3. Add `encoding_format: "base64"` (little-endian float32, which equals vLLM's `native` default on every supported platform) beside `float`, so stock OpenAI clients work. Do not add `bytes`, `bytes_only` or `embed_dtype`.
4. Keep `dimensions` strict (equal to the served dimension, else 400), which is a subset of vLLM's MRL behaviour and fails closed.
5. Keep the input-kind header as the project extension for query versus document role. A `messages` request containing only an image is an "image" role and takes no prefix (card: prefixes are for text only).
6. Mixed text plus image in one message is **`unsupported` in E2** (new code `mixed_input_unsupported`): the card documents interleaving and the chat template supports it, but it does not say how a task prefix interacts with a mixed input, and a retrieval qualification for it would be new work. Fail closed rather than guess.
7. Do not adopt SGLang's `input: [{"text","image","video"}]` form (a different, SGLang-only grammar). It can be added later as an alias without breaking the `messages` form.
8. Optional: add `id` and `created` to the response, as vLLM does; no client needs them.

## 7. Task prefixes, record text and the threshold-set digest (question 6)

- **Qwen today (source-verified):** `qwen_embedding_backend.py:583-586` formats a query as `Instruct: {instruction.strip()}\nQuery:{query}`; documents get no prefix. In-process, `ManagedEmbeddingService._run_batch` passes `instruction` only when the batch role is `query` (`managed_embeddings.py:485-491`); out of process, `_ExternalEmbeddingRuntime.embed` formats queries with `format_qwen_embedding_query` client-side (`knowledge_production.py:200-204`) and sends plain text. The indexer embeds `searchable_text` with role `document` (`knowledge_index.py:286-292`). The instruction is the profile string `knowledge.embedding.instruction` ("Given an image-correction requirement, retrieve applicable authoritative reference evidence." in the shipped example).
- **Gemma (documented):** the prefix is a fixed string chosen by prompt name from the artifact's `config_sentence_transformers.json`: queries `task: search result | query: ` (`SearchQuery`), documents `title: none | text: ` (`Document`); documents with a real title use `title: {title} | text: {content}`; prefixes apply to text only and images are passed without one; omitting the prefix "still works but reduces precision".
- **Mapping onto our forms (assumption):**

  | Our form | Qwen | Gemma 2 |
  |---|---|---|
  | query (role `query`) | `Instruct: <instruction>\nQuery:<query>` | `task: search result \| query: <query>` (prompt name `SearchQuery`) |
  | record text (role `document`, `searchable_text`) | unchanged | `title: none \| text: <searchable_text>` (prompt name `Document`) |
  | image document | not supported | no prefix |

  The Gemma prefix must come from the **verified snapshot file**, not from a literal in source (artifact-bound), selected by a closed prompt-name setting.
- **Where the prefix lives:** for Gemma it belongs in the backend (it needs the verified artifact), applied by role. For a future third-party server that cannot know our header, the client would have to prefix. Our own server cannot be driven by the existing external client without double-prefixing, because the client formats the Qwen envelope and the server (default role `query`) would prefix again. E2 must define one owner per path (open question 1).
- **A2 digest** (`AutoThresholdSet` in `knowledge_auto_bundles.py` on branch `r3-retrieval-a2-20261006`, source-verified there): the fields are `min_dense_cosine`, `per_keyword_max_references`, `candidate_window`, `min_rights_validity_seconds`, `max_blob_bytes`, `allowed_media_types`, `cloud_retention_required`, `fusion_algorithm`, `lexical_weight`, `dense_weight`, `embedding_model`, `embedding_revision`, `dimensions`, `query_instruction_sha256`, `record_text_form` (literal `canonical_json_v1`), `query_normalization`, `unicode_version`, `facet_policy`, `multiplicity_policy`. The A2 review (`tasks/R3_A2_REVIEW_2.md`, N6) already noted that provider kind and dtype are not bound.
- **Digest fields that must change for a Gemma index** (assumption; fold into A2 before it merges, because the digest then needs a new version string):
  1. Replace `query_instruction_sha256` by `query_prompt_sha256` over the exact rendered prefix or envelope template, plus `query_template_id` (for example `qwen3-instruct-envelope-v1`, `embeddinggemma2-prompt-v1`). For Qwen the template is code and the instruction is config; for Gemma both are the artifact string.
  2. Add `document_prompt_sha256` (sha256 of the empty string for Qwen; of `title: none | text: ` for Gemma). Today the document side is implicit, and it changes document vectors.
  3. Keep `record_text_form` for the record text itself (`canonical_json_v1`; N059's prose form B would be a new literal).
  4. Add `embedding_family`, `embedding_dtype` and `embedding_max_length_tokens` (bf16 vs fp32 and truncation both shift cosine; the A2 review N6 asks for dtype).
  5. Add `modality` (`text` or `image`) so a text→image snapshot can never share a digest with a text→text one.
  6. `embedding_model`, `embedding_revision` and `dimensions` stay. The retrieval snapshot descriptor (`reference_retrieval.py:296-303`) already refuses a snapshot whose model, revision or dimensions differ from the settings, so a Qwen snapshot cannot be queried with Gemma settings; the digest closes the gap that prompt, dtype and text form are not in that descriptor.
  7. Bump `AutoThresholdSet.version` (for example to `auto-threshold-set-v2`) and migrate every frozen bundle consumer; stored v1 bundles remain readable only as v1.

## 8. Matryoshka dimensions (question 7)

- **Documented:** native output 768; supported truncations 768, 512, 256, 128. The card says to re-normalise after truncation ("slicing a unit-length vector does not preserve unit length", skipping it "produces plausible-looking scores rather than an error"), and that queries and documents must share a dimension. Card quality table (documented): MTEB multilingual mean 61.36 (768d), 61.17 (512d), 60.41 (256d), 57.89 (128d); MIEB lite 64.64, 64.32, 63.13, 59.06; MMEB v2 overall 59.01, 58.38, 56.24, 45.65. The card calls quality "close to lossless down to 256" and says 128 "degrades multimodal quality substantially".
- **Recommendation (assumption):**
  - The backend serves one configured dimension, default 768, validated to `{128, 256, 512, 768}`.
  - Order: pool, slice the first `d` components, cast to float32, L2 normalise, then validate finite and unit norm (the same order as the Qwen backend at `qwen_embedding_backend.py:304-311`, which the existing N015 live evidence already supports for float32 normalisation).
  - Per-request `dimensions` must equal the served value (existing behaviour); no per-request MRL.
  - Choose 768 for the first release and for E3. Evaluate 512 and 256 in E3 offline by slicing the stored 768-d vectors and renormalising; that adds no model run.
- **Mixed dimensions in one index:** not allowed and already refused. `build_retrieval_snapshot` raises when a record's vector length differs from `settings.dimensions` (`reference_retrieval.py:208-209`), `HybridReferenceRetriever.activate` raises when the descriptor dimension differs, and `_validated_query_vector` rejects a query vector of the wrong length. Note the collision risk: Qwen can be configured to 768 as well, so dimension alone never identifies the space; model, revision and the digest of section 7 do.

## 9. Resources, batching and concurrency (question 8)

- **Weights** (computed, section 2): text+image in bf16 = 877,520,944 bytes (0.817 GiB); text only = 542,005,296 bytes (0.505 GiB); in fp32 the text+image weights double to 1,755,041,888 bytes. The audio encoder (611,223,040 bytes) is not loaded and not allocated, but the file on disk is still 1.49 GB, and it is downloaded in full (one safetensors file).
- **Card figures** (documented): "Effective Size" 440M for text+image, 270M text only, 740M total.
- **Activations (assumption, estimate):** hidden size 512, so the final-layer hidden states are small. The per-layer-embedding signal is `[B, T, 24, 512]` per forward pass, about 201 MB in bf16 for one 8,192-token sequence. An image costs 280 soft tokens by default (card), 70 to 1,120 by setting. With short retrieval texts the total VRAM is dominated by weights plus the CUDA context, so I expect well under 2 GiB for batches up to the configured limits, compared with the measured Qwen peak of 1,255,118,848 bytes allocated (N015). **A measurement is needed**: peak allocated and reserved, per batch size, per modality, in E3, reusing the evidence structure in `embedding_live_smoke.py` (`CudaMemoryEvidence`, `HostMemoryEvidence`, `GpuEnvironmentEvidence`).
- **Host RAM:** safetensors are memory-mapped; the Qwen admission rule requires `max_ram_bytes` at least the weight size. For Gemma the artifact-bound weight size must be the loaded component set (877,520,944 bytes), not the file size; the admission function currently hard-codes `QWEN3_EMBEDDING_MODEL_WEIGHT_BYTES` (`qwen_embedding_backend.py:39`, `:540`) and must become per-family.
- **Sequence limit:** the card gives an 8,192-token window (the config's `max_position_embeddings: 262144` is not the supported limit). Make `max_length_tokens` a validated setting capped at 8,192 for this family.
- **Batching and concurrency (AGENTS section 8):** the existing `ManagedEmbeddingService` already admits concurrent requests, micro-batches compatible requests per role inside a worker, and dispatches to per-device workers. Gemma fits as is for text. Images need their own batch key, because a batch cannot mix the text and image input types; add `image` beside `query` and `document` and keep roles separate in a batch (`_worker`, `candidate.input_kind != first.input_kind`). Padding is right-sided (tokenizer config) and the mask must be applied in the mean. Sliding-window attention and `sdpa` are supported; the bidirectional mask means no prefix KV-cache reuse (the SGLang cookbook makes the same point for the 300M model). Multi-GPU: one worker per device, no model sharding (the model is under 1 GiB per worker). State `unsupported` where a backend cannot overlap or batch.
- **Lifecycle:** reuse the Qwen release sequence (drop model references, `gc.collect`, `synchronize`, clear cuBLAS workspaces, `empty_cache`, host working-set trim) unchanged; the same private cuBLAS hook caveat from N015 applies to `torch 2.14.0`.

## 10. Comparison method for E3 (question 9)

**Data that exists (source-verified):**

- On `main`: no labelled retrieval set. `data/knowledge/candidates/s6-catalog-pilot-2026-09-23.jsonl` (ignored; 53 draft rows, N017) is source-bound catalog research, not labelled queries. `tests/unit/test_embedding_live_smoke.py` and `embedding_live_smoke.py` hold a four-case positive-versus-hard-negative smoke (Vietnamese, English, tags, XML).
- On branch `r3-auto-retrieval-20261006`: N059 section 9.2 specifies a **48-record, 296-query** synthetic set: 192 positives (48 objects x 4 phrasings: English keyword, English keyword plus attributes, Vietnamese with diacritics, Vietnamese without), 24 near-miss, 80 no-match (64 in-domain absent, 16 out-of-domain), with categories uniforms 12, Hanoi landmarks 10, foods 12, cultural items 6, generic control 8; plus N059 section 8 (threshold procedure with a 75/25 split by object, exact binomial bounds, cluster bootstrap) and 9.3 (120 image pairs). Work package A4 builds it; it is a plan today. Reference images come from FLUX.2 Klein 4B or Qwen-Image-2.1 renders (N059 9.1), which text→image retrieval needs.
- **Dependency:** E3 text→text needs the 48 records and 296 queries (text only, CPU-feasible to author); E3 text→image needs the rendered reference images (1 per record, 24 with a second view). If A4 has not delivered, E3 builds the text-only part to N059's specification and reports text→image as `not_run` for lack of images.

**Protocol (assumption, my proposal, consistent with N059 section 8):**

1. **Arms.** Qwen3-Embedding-0.6B at revision `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`, dimensions 1024, documented `Instruct:` query format with the profile instruction (and N059's candidate keyword-to-record instruction as a second arm). EmbeddingGemma 2 at `914f7f89...`, 768 d, bf16, `SearchQuery` for queries and `Document` for records. Record text form A (canonical JSON) and, if A4 delivers it, form B (prose); the same form for both models. Optional Gemma arm: `title: {display name} | text: ...` documents, labelled as an extra arm, not the baseline.
2. **Fairness.** Same queries, same records, same text forms, same truncation policy (each model's own maximum), each model's documented prefix, no query rewriting, raw cosine (both outputs are unit vectors), model-specific dtype per its card (Gemma bf16, Qwen as in the shipped profile). All embeddings go through the production backend and service path, not a re-implementation, and the full raw cosine matrix is hashed and bound to the score identity of section 7.
3. **Ranking metrics (dense cosine only, plus the fused score as a second table):** recall@1, @3, @5, @10, @20 over the acceptable record set, MRR, and nDCG@10 as a secondary view; per language phrasing (4 slices) and per category; near-miss queries reported separately (N059 excludes them from threshold fitting).
4. **Separation:** per model, `s1` (top-1 cosine) for the 80 no-match queries and `s_true` for positives, N95, P10 and gap exactly as N059 step 5; because raw cosine scales differ across models, also report scale-free statistics (ROC AUC between positives and no-match, d-prime, and the true-accept rate at false-accept rates 0.01 and 0.05 with exact binomial bounds). Derive each model's own `min_dense_cosine` with the N059 procedure on the calibration split and report the confirmation split once.
5. **Uncertainty:** cluster bootstrap over objects (B = 2000) for every metric and for the Qwen minus Gemma paired difference; run each embedding pass twice and report the maximum cosine drift between repeats (bf16 nondeterminism). The current explicit reference block is `reference.enabled: true`, `reference.device: cuda`, `reference.dtype: float32`, `reference.allow_tf32: false`; run 6 measures the same baseline arm at both precisions. CPU and bfloat16 references remain explicit selectable alternatives, not the run-6 baseline. See the [comparison report](../../tasks/R3_E3_EMBEDDING_COMPARISON_REPORT.md) for measured drift and the configured-dtype/SDPA precision limits.
6. **Text→image (Gemma only):** text queries (the 192 positives) against image documents (record reference images, no prefix); recall@k and MRR against the set of images of the acceptable record; report separately with the cross-modal score distribution (it differs from text→text, so it needs its own threshold analysis, never the text threshold). No Qwen arm exists for this task; do not invent a baseline.
7. **Latency and VRAM on the 8 GB GPU:** cold load time; warm per-request latency at batch sizes 1, 8, 32 for text and 1, 4 for images, p50 and p95 over a stated repeat count; four concurrent callers showing `max_observed_batch_requests` above 1 (AGENTS section 8, reported apart from acceptance); peak CUDA allocated and reserved per run; VRAM and RAM returned to baseline after unload; one worker; at least five minutes of cool-down between GPU runs; run Qwen and Gemma sequentially, never resident together on the 8 GB card (use the existing GPU lease).
8. **Result class:** GPU live and performance for items 7; quality review for items 3 to 6. No claim about the 400-record corpus, Linux or H200.

## 11. License and use policy (question 10)

- **License (documented):** the model card header states `license: apache-2.0` and links `https://ai.google.dev/gemma/docs/gemma_4_license`, whose page title is "Apache License 2.0" and whose body is the standard Apache License, Version 2.0 text (HTML read raw 2026-10-07). The model is not gated (`"gated": false` in the HF API).
- **Use policy (documented):** the card's "Ethics & Safety" section says "Deployments must adhere to the Gemma Prohibited Use Policy" (`https://ai.google.dev/gemma/prohibited_use_policy`, "Last modified: February 21, 2024", read raw 2026-10-07). It forbids, among other things, infringing content generation, facilitating illegal activity (including child sexual abuse material, violent extremism, unlicensed professional practice) and abuse of services. The card also notes that the model has no post-training safety tuning and that deployers must apply application-level safeguards.
- **Obligations (my reading, not legal advice):**
  - Apache-2.0 attaches obligations to redistribution (license copy, notices). The project keeps weights out of Git (`models/` is ignored) and does not redistribute them, so none triggers by storing the model locally.
  - Record the acknowledgement of the Prohibited Use Policy in the E2 artifact manifest notes and in `implementation-notes.md`. Retrieval of curated reference evidence for an image-correction service is not in a listed prohibited category on a plain reading. The reference collection itself must still respect its own rights decisions (N017).
  - The user should confirm the policy acknowledgement; this note makes no legal determination.

## 12. Design recommendation for E2

This is a proposal to turn into the E2 brief; nothing here is implemented or approved.

### 12.1 Scope

1. **Backend family `embeddinggemma2`** beside the existing `qwen3_embedding`, selectable per profile. Qwen stays the default in every shipped profile.
2. **Standalone service only for Gemma.** `transformers 5.19.0` cannot coexist with the main `.venv` (5.17.0), so the in-process managed composition used by the knowledge server (`compose_production_embedding_runtime`, which builds `TransformersQwenEmbeddingBackendFactory` directly) must refuse the Gemma family. Gemma runs as `embed-serve` from `.venv-embedding-gemma2` and is consumed over HTTPS with a service key, as AGENTS section 8 already requires for independent deployment. The knowledge side reaches it through the external provider path.
3. **Text and image roles** in the backend and wire; video and audio are `unsupported`. **Index integration of image vectors is out of E2** (decision 160d asks for a comparison); the E3 harness embeds images through the service. If the user later wants a text→image retrieval index, it is a separate snapshot kind with `modality: image` in the digest.

### 12.2 Modules to add or change (`src/image_correction/`)

| Module | Change |
|---|---|
| `embedding_gemma2_artifacts.py` (new) | Verify and bootstrap the pinned snapshot, mirroring `qwen_embedding_artifacts.py`: manifest path and SHA-256 constants, exact 14-file allowlist, total 1,525,808,822 bytes, offline verification before any library import, explicit download only through `ArtifactBootstrapper` and `HuggingFaceHubDownloader`. |
| `embedding_gemma2_backend.py` (new) | Factory and backend: verify snapshot, resource admission with the per-family weight bytes (877,520,944 for text+image, 542,005,296 for text only), library validation (`transformers==5.19.0`, `torch` prefix `2.14.0`), `AutoConfig` with `audio_config=None` (and `vision_config=None` when images are not enabled), processor loading with `local_files_only=True` and `trust_remote_code=False`, forward-argument filtering, masked mean pooling, slice, float32 renormalisation, vector validation, prompt rendering from the verified `config_sentence_transformers.json`, image decoding with Pillow and bounds, one executor thread per device, the same release sequence as the Qwen backend. |
| `managed_embeddings.py` | Replace the Qwen literals on `model` and `revision` with a table of approved family identities; allow role `image`; keep the `ManagedEmbeddingBackend` protocol backward compatible for Qwen (a thin adapter) and add a role-aware encode for Gemma; `dtype` validation per family (reject float16 for Gemma). |
| `embedding_server.py` | Add the `messages` request models, `encoding_format: base64`, an `image` role, new error codes (`modality_not_supported`, `mixed_input_unsupported`, `image_invalid`, `image_too_large`), a family-neutral backend factory selection in `compose_managed_embedding_service`, and `family`, `modalities`, prompt hashes in `/v1/service-info`. Existing `input`, `float`, header and error behaviour unchanged. |
| `config.py` and every profile | Extend `KnowledgeEmbeddingSettings` (section 12.3). |
| `knowledge_production.py` | Select the backend factory by family; make the external client prompt ownership explicit (open question 1) instead of calling `format_qwen_embedding_query` unconditionally. |
| `knowledge_auto_bundles.py` (A2 branch) | Digest fields of section 7, coordinated with A2 before it merges. |
| `cli.py` | A bootstrap command for the Gemma snapshot beside `bootstrap_qwen3_embedding_snapshot`; `embed-serve` picks the factory by family. |
| `runtime_pins.py` and `embedding_live_smoke.py` | Family-specific runtime pin check; the smoke already injects `artifact_verifier`, so reuse it with the Gemma verifier and add image and prompt cases. |
| `configs/artifacts/embeddinggemma-2-914f7f89142e33e77833254d9c9b90c3cef7303b.json` (new) | Manifest with repository, revision, 14 files, sizes and SHA-256 (section 2). |
| `requirements-embedding-gemma2.txt` (new) | `-r requirements.txt`, `accelerate==1.15.0`, `safetensors==0.8.0`, `transformers==5.19.0`, `torchvision==0.29.0` (platform torch profile installed first). A dev-only file adds `sentence-transformers==6.1.0` for the parity oracle. |
| Docs | `docs/dependencies-and-environments.md`, `docs/model-storage.md`, `configs/README.md`, `implementation-notes.md`, this index. |

### 12.3 Configuration schema (Configuration impact for the E2 brief)

`KnowledgeEmbeddingSettings` requires every field in every profile (`require_explicit_profile`, `config.py:3539-3547`), so each new field must be added to all shipped profiles (14 in the A2 branch plus the three `configs/services/embedding*.yaml` examples). Proposed fields, all validated, none defaulted in source:

| Field | Validation | Notes |
|---|---|---|
| `family` | `Literal["qwen3_embedding", "embeddinggemma2"]` | Selects the approved identity table; existing profiles say `qwen3_embedding`. |
| `model`, `revision` | Must equal the approved pair for `family` (`Qwen/Qwen3-Embedding-0.6B` at `97b0c614...`; `google/embeddinggemma-2` at `914f7f89...`) | Replaces the hard-coded Qwen check in `validate_provider` and the Literals in `ManagedEmbeddingSettings`. |
| `dimensions` | Qwen 32 to 1,024 (existing); Gemma `{128, 256, 512, 768}` | One served dimension. |
| `instruction` | Qwen: required string; Gemma: `null` | Gemma prefixes come from prompt names. |
| `query_prompt_name`, `document_prompt_name` | Gemma only; closed enums (`SearchQuery`, `QuestionAnswering`, `FactChecking`, `CodeRetrieval` for queries; `Document` for documents); resolved against the verified snapshot file; `null` for Qwen | Strings are artifact-bound, never typed by the operator. |
| `dtype` | Gemma: `bfloat16` or `float32` only; Qwen unchanged | fp16 rejected with a clear error. |
| `attention_implementation` | Gemma: `eager`, `sdpa`, `flash_attention_2` as today, rule that flash needs CUDA and a non-fp32 dtype | Source says sdpa, flash and flex are supported. |
| `max_length_tokens` | Gemma: 1 to 8,192 | Qwen keeps 32,768. |
| `modalities` | Non-empty subset of `{text, image}`; `video`, `audio` rejected as `unsupported` | Qwen: `{text}`. |
| `image_max_soft_tokens` | `Literal[70, 140, 280, 560, 1120]` | Source-verified set; default per profile 280. |
| `max_images_per_input` | 1 in E2 | Mixed input unsupported. |
| `max_image_bytes`, `max_image_pixels`, `allowed_image_media_types` | Positive bounds; subset of `{image/png, image/jpeg, image/webp}` | Wire bounds; consistent with `knowledge.import_limits`. |
| `max_ram_bytes`, `max_vram_bytes_per_worker` | At least the family weight bytes, as today | Per-family artifact-bound weight constant. |
| existing fields (`device_ids`, `worker_count`, `max_batch_inputs`, concurrency, queue, timeouts, `batch_window_seconds`, `idle_timeout_seconds`, `cache_path`, `temp_path`, `gpu_sharing`, `unload_when_idle`) | Unchanged | Each needs a non-default override test for the Gemma family. |
| Service (`embedding_service`) | Existing bind, TLS, key, limits; add `max_request_bytes` large enough for base64 images | Default `2,097,152` bytes may be too small for images. |
| External client | `backend_extension_policy` gains an explicit value for the input-kind header, and a field for who applies prompts (client or server) | Prevents double prefixing (open question 1). |

Literal classes to record in the E2 audit: model and revision, manifest hash, file allowlist, snapshot byte total, per-family weight bytes (`artifact-bound`); prompt strings (`artifact-bound`, read from the snapshot); the `Literal[70,140,280,560,1120]` set and the 8,192 cap (`artifact-bound`); `base64` little-endian float32 (`protocol-bound`); data-URI-only and no-remote-fetch (`safety-bound`); everything else configurable.

### 12.4 Virtual environment (decision 160a)

```
python -m venv .venv-embedding-gemma2          # same interpreter minor as .venv (3.12)
# every command: PYTHONNOUSERSITE=1, TEMP and TMP under .tmp/embedding-gemma2/, PIP_CACHE_DIR under .cache/pip-embedding-gemma2/
.venv-embedding-gemma2\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cu130 torch==2.14.0 torchvision==0.29.0
.venv-embedding-gemma2\Scripts\python.exe -m pip install -r requirements-embedding-gemma2.txt
.venv-embedding-gemma2\Scripts\python.exe -m pip install --no-deps -e .   # project package; closure checked by import
.venv-embedding-gemma2\Scripts\python.exe -m pip check
```

Linux uses `.venv-embedding-gemma2/bin/python`; keep the platform differences in a documented adapter, not in shared logic. Before installing, verify the effective cache and temp paths and the interpreter and `pip` locations (AGENTS section 4). `.venv-embedding-gemma2` must be git-ignored (extend `.gitignore` and the worktree rules that name `.venv`). `image_correction` imports `config.py`, `service_boundary` and more, so E2 must prove the import closure of `image_correction.embedding_server` in the new venv and add whatever `requirements.txt` already pins; do not copy site-packages from `.venv`. Assert the `transformers` and `torch` versions and the `image_correction` import origin at start-up, as the existing pin check does. Only the PM coordinates the install; E2 or the PM records the effective versions, driver and `pip check` result.

### 12.5 Download and verification

1. Add the manifest JSON and its SHA-256 constant (the 14 files and hashes of section 2); `model.safetensors`, `tokenizer.json` and `tokenizer.model` use the LFS hashes from the tree API, the rest were computed from the raw reads. After the first real download, re-hash locally and fail if any value differs from the manifest (the Qwen precedent: "the model and tokenizer LFS digests came from the official immutable tree metadata").
2. Destination `models/embeddings/embeddinggemma-2-914f7f89142e33e77833254d9c9b90c3cef7303b/`, the same project-local rule as the Qwen snapshot. Download only when `model_setup.download_missing` and `allow_network` are true, through the staged, locked bootstrap (`ArtifactBootstrapper`), into the validated destination, with `HF_HOME` and caches under `.cache/`.
3. Runtime verification is offline before any library import: exact file set, sizes, SHA-256, no symlinks, provenance marker, as `verify_qwen3_embedding_snapshot` does. The prompt strings and `modules.json`/pooling config are read from the verified files.
4. Never substitute another revision or `main`.

### 12.6 Evidence binding

Bind into every live evidence file and into the digest: repository, revision, manifest SHA-256, family, dtype, attention implementation, `max_length_tokens`, dimensions, prompt hashes, modalities, `transformers`, `torch`, `torchvision` and Pillow versions, Python, OS, driver and GPU; the implementation SHA-256 (`_implementation_sha256` pattern in `embedding_live_smoke.py`); the input set hash and the raw cosine matrix hash for E3. Evidence is class-labelled (GPU live, performance, quality review).

### 12.7 Tests (E2)

- **Config:** every new field valid and invalid (the rejected values listed above), every profile loads, non-default override per field, Gemma rejects `float16`, rejects `audio` or `video` modality, rejects a prompt name outside the closed set, rejects an identity mismatch.
- **Artifacts:** verifier on a synthetic tiny snapshot directory plus a manifest with mutated size, hash, extra file, missing file, symlink and wrong revision; no download in verification.
- **Backend (CPU, fake libraries as in `test_qwen_embedding_backend.py`):** masked mean pooling including padding, slice then float32 renormalisation for 128/256/512/768, vector validation (NaN, non-unit), exact prompt strings from a fixture snapshot, forward-argument filtering, role handling, image role without prefix, resource admission with the per-family weight bytes, cleanup ordering and idempotent close.
- **CPU live (optional, new venv, not in the default suite):** build `EmbeddingGemma2Model` from a tiny random `EmbeddingGemma2Config` with `audio_config=None` (no download) to execute the real classes, the processor and the `AutoModel` mapping.
- **Server:** the new `messages` grammar (valid, batched, `video_url`, `input_audio`, non-`data:` URL, oversized image, malformed base64, mixed input), `encoding_format` float and base64 round trip, unchanged legacy requests, error codes, size limits, concurrency and micro-batching by role.
- **Properties (Hypothesis, per bug-class discipline):** the message-part and data-URI parsers fail closed on any non-allowlisted input; MRL output is unit-norm and prefix-consistent; base64 decode equals the float list.
- **Parity (dev-only, GPU or CPU live):** our vectors versus `SentenceTransformer` 6.1.0 on the real snapshot.
- **Targeted mutants** on the changed lines (pooling mask, slice order, normalisation, dtype check, data-URI check, family identity check).

## 13. Risks and open questions

**Risks**

1. **Brand-new release.** `transformers 5.19.0` and the model are one day old; behaviour may change in 5.19.x. Mitigation: exact pins and a revision-pinned manifest.
2. **Unexecuted loading paths.** `AutoConfig`/`AutoProcessor` resolution, the processor's extra output keys, and `audio_config=None` loading are source-read only.
3. **fp16 NaN** if a profile selects float16; validation must reject it and the vector validator must catch it.
4. **bf16 nondeterminism** shifts cosines near a threshold; E3 measures repeat drift, and the digest binds dtype.
5. **Same-dimension collision** (Qwen at 768 equals Gemma at 768); mitigated by model and revision in the snapshot descriptor and by the digest.
6. **Double prompt prefixing** between our external client and our own server (open question 1).
7. **Venv divergence:** two environments mean two dependency sets to keep in sync; a shared package change must be validated in both.
8. **Image input surface:** decompression bombs, malformed data URIs, large base64 bodies; bound bytes, pixels and media types, decode in a bounded worker, never fetch URLs.
9. **No upstream server:** vLLM and SGLang cannot serve this model, so "behaves like vLLM/SGLang" is wire-level only and our server is the only implementation.
10. **E3 data dependency:** the synthetic set and images are an A4 deliverable; slippage blocks text→image.
11. **Prohibited Use Policy acknowledgement** is a user decision.
12. **Per-token PLE memory** at 8,192 tokens grows linearly with batch size; the batch bound must come from a measurement.

**Open questions for the PM or user**

1. **Prompt ownership.** Should our server always apply prompts by role (header), and the external client send raw text plus the header (needs a `backend_extension_policy` value)? My recommendation: yes for our own service, client-side formatting only for third-party servers.
2. **Text→image index.** Is a text→image knowledge index wanted after E3, or is E3 comparison-only? E2 assumes comparison-only.
3. **Mixed text+image inputs.** Accept `unsupported` in E2 and qualify later? My recommendation: yes.
4. **Record text for Gemma.** Use `title: none | text:` (baseline) or add a titled arm in E3? My recommendation: baseline plus one labelled arm.
5. **A2 coordination.** Fold the digest fields into A2 before it merges, or version the digest after? My recommendation: before.
6. **License.** Does the user acknowledge the Gemma Prohibited Use Policy?
7. **H200 driver.** Is a CUDA 13.0 driver available on the H200 host? Unconfirmed.
8. **Default `max_request_bytes`** (2,097,152) may block base64 images; confirm a larger bound for the Gemma profile.

## 14. Validation still required

The following were `not_run` at the original research handoff. This section is not an E2 installation/parity acceptance record; E3's later measured scope is identified separately below.

- Install the pinned set into `.venv-embedding-gemma2` and run `pip check`; import `transformers.EmbeddingGemma2Model` and `EmbeddingGemma2Processor` (the wheel contains them, section 3).
- Load a tiny random-weight config on CPU to confirm `AutoModel`/`AutoConfig` resolution and that `audio_config=None` builds no audio tower.
- Download the pinned snapshot (explicit user permission already given in 160b) and re-hash every file against section 2; then load it with `audio_config=None`, confirm no unexpected-key failure from the audio weights, and read the processor's output keys against the model's forward signature.
- Parity test of our pooling against sentence-transformers 6.1.0.
- E3 text retrieval quality, end-to-end HTTP latency, allocator/sampled board memory, micro-batching and process/port/VRAM return are now recorded in immutable run `runs/r3-e3/20261008T084754.079726Z`, source commit `8fcce1783831ffe467a6b498ae1534fa49b045b7`; the [comparison report](../../tasks/R3_E3_EMBEDDING_COMPARISON_REPORT.md) owns the exact values and source map. All variant/form threshold confirmations fail; measured synthetic ranking does not accept a production threshold or default switch. Text→image (missing A4 rendered references), warm-pool latency, RAM return certification, parity, Linux/H200 and multi-GPU remain unqualified by that run.
- Confirm the H200 driver for CUDA 13.0.

## Index update

[README.md](README.md) in this directory carries the N060 row.
