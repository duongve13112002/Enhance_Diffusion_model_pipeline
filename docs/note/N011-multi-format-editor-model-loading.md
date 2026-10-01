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

## Prior implementation evidence (before D3)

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

## 2026-10-01 D3 Attempt 1: implemented safetensors layouts (CPU/source candidate)

`editor_safetensors.py` registers the selected package descriptor after proving its actual local closure. The implemented identities are Klein 4B distilled/native-mask and Qwen-Image-2.1/reference-edit, each as a complete Diffusers snapshot or a single transformer component plus official companions. Descriptors are `not_live_qualified`; other variants/tasks retain unsupported entries. Existing GGUF artifact hashes and mappings are unchanged.

Evidence was read directly from the shared read-only environment, with no internet or installation: Diffusers 0.41.0.dev0, Git `e0118ade2f60234c41bacf40330a7e2f61108849`; Transformers 5.17.0; torch 2.14.0+cu130; accelerate 1.15.0; safetensors 0.8.0; WeeLLM 0.1.0 at `de0fa799329d24448fbdad65fcea57eaa6d653ba`. The Diffusers pin checker passed. `single_file_model.py:197-204` registers both component classes; lines 347, 359, 460 and 506 consume explicit config, local_files_only, subfolder and the checkpoint converter. `pipeline_utils.py:640,785,788` implements task-specific from_pretrained with local_files_only and torch_dtype. Transformer converters are in `single_file_utils.py:3828` (FLUX.2) and `:4232` (Qwen 2.1). Class signatures and file origins are recorded in ignored `.tmp/d3-api-evidence.txt`.

WeeLLM's `io/seeker.py:54-65` and `io/safetensors/disk_seek.py:70-80` read native Diffusers tensor names; they do not apply the original BFL/ComfyUI single-file mapping. The new worker path therefore uses pinned Diffusers directly, with provider `diffusers_local` and runtime `diffusers-0.41.0.dev0-e0118ade2f60-safetensors-v1`. Snapshots load by from_pretrained. Components load the transformer by from_single_file(config=local companion root, subfolder=transformer), then inject it into the task-specific companion pipeline. Klein explicitly sets is_distilled=True. No pipeline-level GGUF loading or on-disk conversion occurs. Attempt 2 does not advertise Qwen ComfyUI files; their official provenance is unverified. Only official Diffusers-convention Qwen selections remain implemented.

Preflight checks bounded safetensors bytes/offsets/dtypes, sharded weight-map membership, original key conventions, duplicate remap targets, exact pinned-class serialized canonical names/shapes including buffers (Attempt 2 handles declared tied aliases), every companion, and the selected immutable ArtifactManifest/marker with file sizes/hashes. Official companion bytes remain bound to the existing approved metadata manifests; a self-consistent differently sized variant config cannot redefine the model. Direct Diffusers component keys and original BFL keys have explicit loader adapters. The prefixed Qwen ComfyUI mapping primitive is tested, but its selected loader path is refused in Attempt 2 pending verified official provenance. Changing a filename cannot make GGUF bytes into safetensors. Header-only inspection of the existing approved FLUX VAE found BF16 weights and scalar I64 `bn.num_batches_tracked`; the new parser permits that exact buffer role and refuses integer parameter weights. The older Qwen-specific parser is unchanged.

Materialized weight bytes must fit both the configured per-worker RAM and usable VRAM budgets before loading. This is a minimum weight-footprint check, not activation/latency/live-fit evidence. Parent watchdogs, per-device workers, request overlap/micro-batching, finite-value checks and unload-on-idle remain the existing mechanisms. Streaming prefetch/cache controls must be false on the new layouts. GPU offload/lifecycle/timeout/concurrency defaults do not change. New code is included in affected source hash scopes; old report bytes are preserved and are not rebound.

Synthetic CPU tests use small tensors and explicitly labelled shape/loader doubles, plus the real pinned classes on meta and the real converters on meta. Live loading, hardware fit, endpoint qualification, concurrency, editing quality, Linux/CI and paid calls remain not_run. This candidate still needs independent agent review and PM integration; the final task report records actual suite results and the shared-environment test limitation.

## 2026-10-01 Attempt 2: tied serialization and qualification boundary

Both independent Attempt 1 reviews returned NOT READY. Installed Transformers 5.17.0 source was read: `models/qwen3/modeling_qwen3.py:432` declares `_tied_weights_keys = {"lm_head.weight": "model.embed_tokens.weight"}`; `modeling_utils.py:2475-2484` returns no ties unless the config declares them, and `:1305` populates `all_tied_weights_keys`. `_SerializedShapes` uses this expanded declaration only with explicit validated companion `tie_word_embeddings: true` and confirms actual parameter identity plus shape/dtype on meta. Canonical storage remains mandatory; optional stored aliases must match shape/dtype and count once. Tiny real pinned Qwen3 CPU serialization, both layouts and both stored forms are tested without patching `_expected_shapes`; synthetic companion authority is explicitly test-owned. No official Klein index exists locally, so that index read and real-layout loading remain not_run.

Tracked tests now exercise independent RAM/VRAM/reserve admission, symlink/junction resolution doubles, foreign source/revision with refreshed test manifests, companion identity through real `_expected_shapes`, every offline flag, unsupported dtypes and qualification startup refusal. Qwen unused logits are discarded before device transfer, retaining conservative admission for the initial full text encoder. Legacy private path names remain documented projections; public safetensors fields are neutral. Parent meta preflight and repeated full worker hashing retain unmeasured RSS/startup costs; no served route can reach them until P4 identity-specific qualification support. The managed listener and normal/concurrency factories return `qualification_required`; current GGUF capability-prefix gates remain GGUF-only. Changed source stales GGUF base/service/HTTP, served micro-batch/capacity-one and SDXL service evidence; the task report inventories concrete paths. Preserve and requalify evidence, never rebind it.

## 2026-10-01 Attempt 3: stored alias bytes decide shared storage

Both Attempt 2 re-reviews found one residual: header equality (shape and dtype) of a stored tied alias does not make the pinned loader share storage. Installed Transformers 5.17.0 `modeling_utils.py:2547-2573` compares the two loaded tensors with `torch.equal` and, when they differ, logs a warning, removes the tie and keeps two storages. The approved Klein geometry (151936 x 2560 in BF16) would then hold about 0.72 GiB beyond the admitted footprint.

Preflight now streams the stored alias and canonical payloads from their header offsets (single file or any two shards) and refuses a differing alias with `tied_alias_value_mismatch`. Weights are never replaced. An equal alias shares storage and is counted once; an absent alias is unchanged. The comparison is byte-exact; Attempt 3 therefore still admitted a NaN-bearing identical payload although `torch.equal` would untie it (corrected in Attempt 4 below). Cost: up to two extra reads of the alias and canonical payloads (about 0.78 GB each) per preflight, repeated in the worker; not measured.

The approved FLUX companion manifest pins the official VAE weight; the safetensors package now hash-verifies every file of that manifest, including `vae/diffusion_pytorch_model.safetensors`, with a streaming digest. The Qwen metadata manifest pins no weight file; Attempt 3 left the separate Qwen F32 VAE manifest unapplied (corrected in Attempt 4 below). The Qwen safetensors/ComfyUI single-file layouts are unchanged otherwise.

`_require_route_layout_qualification` now guards the three evidence-reading route factories (`flux_service_from_settings`, `qwen21_service_from_settings`, `qwen21_capacity_one_service_from_settings`) before any binding read, for both the default local settings and the named-route settings. Evidence checks are unchanged. Synthetic CPU fixtures only; live loading is not_run.

## 2026-10-01 Attempt 4: NaN aliases and the Qwen F32 VAE pin

Installed Transformers 5.17.0 `modeling_utils.py:2564-2573` ties a stored alias only when `torch.equal(source, target)` is true. A tensor containing NaN is never equal to itself, so a stored alias that is byte-identical to its canonical tensor but contains NaN still keeps two storages. Attempt 3's byte comparison admitted it and counted it once; a probe reproduced 326,006 admitted bytes against 1,024 more BF16 bytes retained by the loader (about 0.72 GiB for the approved Klein geometry).

Decision: refuse, with the new code `tied_alias_nan_payload`. Counting the alias separately was rejected: the tied architecture declares one shared embedding, a NaN embedding is not a usable checkpoint, and admitting it would load invalid weights while merely making the budget honest. Preflight streams the canonical payload (the alias is byte-identical at that point) in `_IO_CHUNK_BYTES` blocks and carries leftover bytes across blocks, so an element split by a block boundary is still checked. The IEEE-754/bfloat16 layouts are protocol-bound: BF16 magnitude above `0x7F80`, F16 above `0x7C00`, F32 above `0x7F800000`, sign bit masked (`_NAN_LAYOUTS`). Only BF16, F16 and F32 can reach this path because I64 is refused except the FLUX VAE counter. The scan assumes little-endian hosts (Windows and Linux on x86/ARM) and refuses otherwise. It uses lazily imported torch views; the extra cost is one more read of the canonical payload (about 0.78 GB for the approved Klein text encoder), unmeasured.

The Qwen package now also verifies the separately approved F32 VAE manifest (`QWEN21_VAE_MANIFEST_PATH` and `_SHA256`): `vae/diffusion_pytorch_model.safetensors` must match the pinned size and SHA-256 with the same streaming digest as other companion files. A different, renamed or sharded Qwen VAE is refused (`missing_companion` or `artifact_identity_mismatch`) until P4 reviews that identity; this narrows the Qwen safetensors selection to the official VAE. Tests use synthetic safetensors on CPU (including a labelled synthetic VAE pin and the real approved VAE manifest copied without its weight); live loading is `not_run`.
