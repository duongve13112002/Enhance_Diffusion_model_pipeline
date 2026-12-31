> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Qwen-Image-2.1 Companion Mapping Gate

## Task brief

- **Task name:** Q21-MAPPING-GATE.
- **Responsible role:** AI Engineer, read-only architecture research.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol in the continuing Q21 assignment.
- **Reasoning effort and reason:** The explicit `high` Q21 dispatch remains in effect; quantization and architecture conversion require exact source and tensor evidence.
- **Objective:** Determine whether the selected community Q4_K_M transformer, int8 Qwen3-VL encoder and BF16 VAE can form a complete WeeLLM/Diffusers component package before the 14.63 GB acquisition.
- **Current status:** `DISCOVERY`; no large weights, GPU inference or service run. This is not a capability registration.
- **What was already done:** N016 and the package task pin sources/hashes, verify the 18 official metadata files locally and record bounded remote safetensors-header counts. The selected community companions have divergent raw key conventions.
- **Scope and affected files:** Pinned official model metadata/index, community safetensors headers, pinned WeeLLM d833211 source and upstream ComfyUI source. Research note only; no runtime, dependency, profile or model edits.
- **Expected output:** File-to-component mapping, quantified raw/normalized names and shapes, quantization semantics, unsupported combinations and the exact next implementable gate.
- **Acceptance criteria:** Distinguish official documentation, source inspection and bounded remote-header observations from local full-weight or GPU proof. A remap proposal may not be called complete without full required-key/shape/dtype and dequantization coverage.
- **Constraints and security cautions:** No secret, large-weight download, GPU, provider call or global cache. Do not alter shared FLUX paths while hash-bound live reports are refreshed.
- **What must not be repeated:** Do not infer readiness from GGUF extension, file count, a README support claim or a 200 response.

### Configuration impact

None: read-only research and package-compatibility evidence. A later converter/runtime edit must complete its own pre-edit Configuration impact and audit.

## Findings and evidence

| Component | Selected source and actual header/source evidence | Required by pinned official model | Current WeeLLM path | Gate |
|---|---|---|---|---|
| Transformer | Community Q4_K_M GGUF is 4,604,557,984 bytes by pinned checksum/tree metadata. Its actual GGUF tensor directory has **not** been read locally or remotely. | Official `QwenImage21Transformer2DModel`, 32 blocks, exact model state names/shapes. | Pinned `QwenImage21KeyMap` passes most GGUF names through and splits fused `img_mlp.gate_up.weight`. | Mapping source exists, but no full GGUF key/shape coverage or live load evidence; unsupported for runtime admission. |
| Text encoder | Community safetensors header: 1,258 entries, BF16/F32/I8/U8. Official text index: 750 names; 352 raw exact intersections. After excluding 254 `weight_scale` and 254 `comfy_quant` entries and applying the ComfyUI inverse prefixes, a bounded header comparison yielded 749/750 official names; the one remaining pair was official `model.language_model.norm.weight` versus community `model.norm.weight`. The final norm rule is source-plausible but was **not rerun** after adding it. | `Qwen3VLForConditionalGeneration` state, 750 indexed names plus every expected shape/dtype and quantized-matrix conversion. | Safetensors seeker preserves raw keys; Qwen3-VL streamer passes names into `set_module_tensor_to_device` and multiplies int8 weights by `weight_scale`. The separate GGUF Qwen3VL keymap has the prefix conversion, but this selected encoder is safetensors, so that GGUF map is not applied. | The direct safetensors route is unsupported. Even if all 750 names remap, ComfyUI `comfy_quant`/convrot semantics and every shape remain unproven; naive int8-times-scale is insufficient evidence. |
| VAE | Community and official VAE headers contain 238 tensors each, with zero raw exact-name intersections; e.g. community `decoder.conv1.weight` versus official `decoder.conv_in.weight`. | `AutoencoderKLQwenImage21` with exact Diffusers state names/shapes and image encode/decode behavior. | WeeLLM VAE helper only maps legacy attention aliases such as `query` to `to_q`; it does not map the observed ComfyUI/Wan VAE structure. ComfyUI identifies this package as a Wan 2.2-style temporal-kernel-1 RGBA `WanVAE`. | No complete VAE name/shape conversion is demonstrated. Reject before acquisition/inference. |
| Processor/scheduler/config | 18 official non-weight files, 15,996,016 bytes, locally hash-verified under manifest `c6abd8954c582b2ac3bbb893c71dc37fbd8d9686dc5eed675d14ffe6b763e949`. | Official model index expects Qwen3-VL processor/encoder, QwenImage21 transformer/VAE and Euler flow scheduler. | Pinned WeeLLM factory reads local model index and loads components, but installed Diffusers 0.40.0 lacks the required Qwen21 classes; installed WeeLLM is older than the selected commit. | Metadata integrity passes; runtime dependency/API closure and component compatibility do not. |

Source distinctions: official pinned [model index](https://huggingface.co/Qwen/Qwen-Image-2.1/blob/b3179ad355be050328e483a9dfdd9e60cd62adfa/model_index.json) and [encoder index](https://huggingface.co/Qwen/Qwen-Image-2.1/blob/b3179ad355be050328e483a9dfdd9e60cd62adfa/text_encoder/model.safetensors.index.json) are metadata evidence. The pinned [WeeLLM Qwen21 GGUF map](https://github.com/Jit-Roy/WeeLLM/blob/d833211e8f307282db2147dc2c9a92bf4363bf5b/weellm/io/ggufs/keymaps/transformers/qwen_image_21.py), [Qwen3VL GGUF map](https://github.com/Jit-Roy/WeeLLM/blob/d833211e8f307282db2147dc2c9a92bf4363bf5b/weellm/io/ggufs/keymaps/text_encoders/qwen3vl.py), [text streamer](https://github.com/Jit-Roy/WeeLLM/blob/d833211e8f307282db2147dc2c9a92bf4363bf5b/weellm/models/text_encoders/qwen3_vl_for_conditional_generation.py), [safetensors seeker](https://github.com/Jit-Roy/WeeLLM/blob/d833211e8f307282db2147dc2c9a92bf4363bf5b/weellm/io/safetensors/disk_seek.py) and [VAE streamer](https://github.com/Jit-Roy/WeeLLM/blob/d833211e8f307282db2147dc2c9a92bf4363bf5b/weellm/models/vaes/autoencoder_kl.py) were source-inspected. ComfyUI's [Qwen21 encoder wiring](https://github.com/Comfy-Org/ComfyUI/blob/master/comfy/sd.py) and [quantization operators](https://github.com/Comfy-Org/ComfyUI/blob/master/comfy/quant_ops.py) explain its separate key convention and convrot marker. No weight tensor payload or inference output was inspected.

## Next implementation gate

1. Pin a Qwen21-capable Diffusers/WeeLLM dependency set without silently changing the shared FLUX environment. Establish the expected model states on meta and record exact installed versions/signatures.
2. Implement a component-specific, deterministic conversion plan for safetensors encoder and VAE, including `comfy_quant` and scale interpretation. Compare **all** post-conversion names, shapes and dtypes with the selected expected models. Resolve the final-norm behavior and every extra/missing key explicitly.
3. Inspect the selected GGUF's complete tensor directory and the Qwen21 split mapping, then compare every transformed key/shape. Only after all three components close should the exact 14.63 GB set be acquired locally and hashed.
4. Run bounded 8 GB load/inference, ordered multi-reference, true concurrent calls and full durable correction flow as separate live gates. Current evidence cannot establish any of these.

## Completion report

- **Work completed:** Read-only pinned-source and bounded-header mapping audit.
- **Result and evidence:** A plausible encoder prefix map exists but does not settle ComfyUI convrot quantization; VAE and transformer full coverage are absent. The exact selected three-component package is not ready for WeeLLM/Diffusers admission.
- **Important changes and reasons:** No runtime or package files changed for this research task; every conclusion above is source/header qualified.
- **Problems, risks and remaining work:** Complete encoder/VAE/transformer conversion, compatible dependency set, license boundary, 8 GB resource fit and service/full-flow quality remain open.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime setting changed | None: research only | Pinned source/header audit | Not applicable | Not applicable | Not applicable |

## Handoff

- **Current status:** `DISCOVERY`; selected package is not loader-qualified.
- **What was already done:** Pinned 18-file metadata verified locally; raw and tentative normalized companion names quantified; WeeLLM/ComfyUI source gaps identified.
- **What the next agent must do:** First resolve the independent download-deadline gate, then develop and verify full conversion contracts before large acquisition and real Qwen service/full-flow work.
- **What must not be repeated:** Do not state 750/750 encoder names, VAE conversion, GGUF coverage, 8 GB viability or live multi-reference as proven by this task.
