# N011: Multi-format FLUX.2 and Qwen Image Model Loading

Status: user-confirmed Sprint 5 requirement and implementation design. Owner: project PM. Created and accessed: 2026-09-13.

## Question and purpose

How should self-hosted editor services accept either a complete Diffusers repository layout or separate Hugging Face/ComfyUI-style model components without repeating the FLUX.1-versus-FLUX.2 GGUF mapping defect, and how should the design extend beyond FLUX.2 Klein to other FLUX.2 and Qwen Image variants?

This note defines the loader boundary and evidence required before any family/variant/format combination is advertised. It does not claim that every listed model has been downloaded or live-qualified.

## User-confirmed requirement

- A user may provide a project-local model file or directory. Valid local content is preferred; missing content may be acquired only through the existing explicit pinned-download policy.
- Editor services must support complete Diffusers repository/snapshot layouts and separate component files commonly published for ComfyUI on Hugging Face.
- The design applies across supported FLUX.2 variants and Qwen Image, not only FLUX.2 Klein.
- Services remain provider-neutral, concurrent and multi-GPU-ready. A model format does not change the service wire contract.

## Inspected primary evidence

- Hugging Face Diffusers [local pipeline loading](https://huggingface.co/docs/diffusers/main/using-diffusers/loading) states that a local complete repository path is accepted by `from_pretrained` and is not refreshed from the Hub implicitly.
- Diffusers' official [GGUF documentation](https://github.com/huggingface/diffusers/blob/main/docs/source/en/quantization/gguf.md) states that GGUF uses a model/component class `from_single_file` plus `GGUFQuantizationConfig`; pipeline-level GGUF loading is not supported. A Diffusers-format GGUF also requires the matching configuration path and subfolder.
- Diffusers' [Qwen Image documentation](https://huggingface.co/docs/diffusers/api/pipelines/qwenimage) exposes distinct generation, edit, edit-plus and inpaint pipeline contracts. Their source/reference/mask capabilities cannot be inferred from the shared transformer class.
- ComfyUI's [FLUX.2 Klein guide](https://docs.comfy.org/tutorials/flux/flux-2-klein) publishes separate diffusion-model, text-encoder and VAE components for base/distilled 4B and 9B variants. ComfyUI's [FLUX.2 example](https://github.com/comfyanonymous/ComfyUI_examples/blob/master/flux2/README.md) likewise uses separate diffusion, text-encoder and VAE files.
- Current project-local source inspection compared the exact Q4_K_M GGUF metadata to the Diffusers 0.40 `Flux2Transformer2DModel` state dictionary. Both contain 169 required entries after one precise alias correction. Pinned WeeLLM maps BFL `time_in` to the FLUX.1 name `time_text_embed`, while Diffusers FLUX.2 requires `time_guidance_embed`; the two unmatched timestep matrices remained on `meta` and caused unstable/non-finite output.

## Design decision

Introduce a typed model-package descriptor with independent fields for:

- model family and exact variant;
- task/capability such as generation, instruction edit or native-mask edit;
- package format: complete Diffusers snapshot, single-file safetensors component or GGUF component;
- quantization/storage dtype and compute dtype;
- immutable repository, revision, file size and digest identity;
- required companion configuration, tokenizer/processor, text encoder, VAE and scheduler artifacts;
- loader adapter and verified source-to-runtime key convention.

Each adapter must inspect metadata before loading, select a source-verified model/component API, normalize keys only through a versioned explicit mapping and require exact required-key name/shape coverage. Unknown, ambiguous, mixed-family or incomplete packages fail before GPU allocation. Extension, filename and directory name are diagnostics only, never sufficient identity.

Complete Diffusers snapshots use the exact task-specific pipeline class with offline `from_pretrained`. Single-file safetensors or GGUF packages load the architecture-specific component class and inject it into a separately verified local pipeline closure. They must not be passed to a generic pipeline-level single-file loader when the installed library does not support that contract.

FLUX.2 and Qwen Image share the registry and validation stages but retain separate adapters and capability manifests. FLUX.2 Klein base/distilled and 4B/9B identities remain distinct. Qwen Image generation/edit/edit-plus/inpaint identities remain distinct. Supporting one combination never advertises another automatically.

## Current implementation evidence

The initial FLUX.2 Klein GGUF adapter now performs the exact timestep alias bridge and refuses any remaining missing or extra transformer keys before compute. Focused CPU/static checks passed. The final explicit-prompt Windows/RTX 5070 run completed full, partial, empty and a true two-item batch without non-finite values. It recorded 4,868 MiB peak board use and 15,450,628,096 bytes peak process-tree RSS under the 6 GiB total VRAM/1 GiB reserve/16 GiB RAM profile, reaped every transient child and returned board memory to 0 MiB. Visual outputs are coherent and demonstrate mask influence, but empty/partial outputs are not pixel-exact.

The shared registry/preflight is now implemented in `editor_model_packages.py`. It models complete Diffusers snapshots and architecture-component layouts independently from safetensors/GGUF format, validates exact family/variant/task/quantization/key-convention identity, companion closure, immutable artifact bindings and bounded tensor coverage metadata, and rejects missing/extra/key-shape mismatches before adapter selection. The current registration binds only the exact Klein 4B distilled native-mask package and its three approved manifests to `flux2_klein_native_mask`, marked private-evaluation-only. Known other FLUX.2 and Qwen Image task identities are schema-only `unsupported` registrations with no adapter or capability. A later Windows/RTX 5070 private service qualification admitted two independent callers, observed one two-item compatible batch, retained both raw candidates and verified service, worker and GPU teardown. It did not mint production capability.

## Required Sprint 5 validation

- Add registry/config contracts and fail-closed metadata inspection for the two package-layout families.
- Retain the exact FLUX.2 Klein GGUF coverage regression and add representative synthetic metadata tests for another FLUX.2 variant and Qwen Image without downloading large checkpoints.
- Implement or advertise a family/variant/format combination only when its real adapter is complete; otherwise return `unsupported` with setup guidance.
- Keep live acquisition and quality qualification artifact-specific. The current 8 GB host must not download or claim every FLUX.2/Qwen Image checkpoint.
- Run editor-service request-overlap evidence separately from a model's internal two-item batch evidence.
- Preserve Windows/Linux contracts and future per-device dynamic worker selection; physical multi-GPU remains a separate live gate.

## Open risks

- WeeLLM still lacks repository license text at the pinned commit, so its current adapter remains private-evaluation-only.
- ComfyUI and third-party GGUF/safetensors publishers may use different key conventions or incomplete metadata. Every exact artifact requires its own immutable manifest and mapping evidence.
- A checkpoint may fit storage and streamed VRAM but still exceed RAM, activation or latency budgets. Format acceptance is not a performance claim.
- The remaining Sprint 5 success gate is an accepted real edit through the complete correction/verification result path, not only backend qualification.
