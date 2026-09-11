# Configuration Specification

The example below is implemented as [dev.yaml](dev.yaml) and validated by the Sprint 1 configuration loader/doctor. It does not prove any model or cloud provider is available. All deployment choices must be configurable, validated and recorded with their effective values. Stable safety/protocol constants are not interchangeable with user settings.

## Configuration precedence

Define and document one precedence order, for example defaults, file configuration, permitted environment overrides and explicit CLI overrides. Resolve relative model paths against a documented project/config base, not a varying working directory. Reject unknown settings, contradictory permissions and invalid ranges. Never let VLM output choose providers, credentials, device counts, paths or verified-capability flags.

## Illustrative 8GB development profile

```yaml
schema_version: "0.5"
profile: dev_gemini_8gb
paths:
  project_root: .
  model_root: ./models
  cache_root: ./.cache
  temp_root: ./.tmp
  wheelhouse_root: ./wheelhouse
  build_root: ./build
  output_root: ./runs
  secret_root: ./.secrets
model_setup:
  download_missing: false
  allow_network: false
  inference_local_only: true
  hf_token_file: ./.secrets/huggingface.token
vision:
  provider: openai_compatible
  base_url: http://127.0.0.1:8080/v1
  model_alias: qwen35-2b
  required_weight_format: gguf
  required_quantization_bits: 2
  quantization_variant: null
  artifact_manifest_path: null
  gguf_model_path: null
  mmproj_path: null
  placement: cpu
  thinking: false
  structured_output: capability_checked
segmentation:
  backend: transformers_sam3
  model_path: null
  local_files_only: true
  device: cuda
  dtype: bfloat16
  image_profile: pretrained_default
  instance_threshold: 0.5
  mask_threshold: 0.5
  reuse_vision_features: true
  worker_lifecycle: per_request
editor:
  provider: gemini
  model: gemini-3.1-flash-image
  mask_mode: visual_hint
  visual_mask_guide: true
  api_key_file: ./.secrets/gemini.api-key
retrieval:
  backend: local_semantic_index
  device: cpu
  knowledge_path: ./data/knowledge.jsonl
  embedding_model_path: null
policy:
  allow_cloud: false
  allow_pose_change: false
  allow_layout_change: false
  allow_global_edit: false
  placement_approval: review_required
  preservation_mode: pixel_exact
  require_same_size: true
  reference_asset_paste: false
  generated_region_reinsert: false
execution:
  strategy: dynamic_queue
  gpu_ids: [0]
  gpu_count: 1
  max_gpu_workers: 1
  max_concurrent_requests: 1
  max_edit_rounds: 1
  max_extra_vlm_calls: 1
  resource_residency: unload_when_idle
  idle_grace_seconds: 0
  allow_warm_pool: false
  save_artifacts: true
```

Null model paths mean resolve the documented per-component location under the model root, not search global caches. Every configured environment/model/cache/temp/wheel/build/secret/output path must resolve inside the project root; an invalid or escaping path must fail. The example disables downloads and cloud until authorized; enabling permitted bootstrap downloads must store artifacts under the project root. Gemini model IDs and capabilities must be verified at implementation time, not assumed current because they appear here.

The Qwen configuration deliberately marks the exact 2-bit quantization profile and artifact manifest as unpinned. Implementation must replace these with a validated exact variant, GGUF/projector revisions and hashes before readiness; it must not resolve the generic alias to another quantization silently.

The example uses the user's preferred `pixel_exact` mode. The user may select `semantic`; the effective mode is recorded per run. `pixel_exact` requires tested backend evidence and returns `unsupported` or `needs_review` when unavailable. It never authorizes hidden source-pixel compositing.

Thresholds of 0.5 are starting examples, not optimized measured values. Log effective non-thinking, dtype, cache and JSON modes. Do not silently ignore an unsupported setting.

`unload_when_idle` means no model, GPU lease, CPU worker or project-owned server remains resident after the queue has no runnable or in-flight task. Cleanup applies after success, failure, timeout, cancellation and tests. A future warm-pool profile requires explicit user approval plus bounded resource budgets and an idle timeout; it is never inferred from a performance target.

## Other profiles to implement

The CPU-agent profile disables GPU-heavy/live model work and uses bounded test fixtures; it does not silently mock a requested live run. The local profile selects its own endpoint, alias, model path, mask mode and evidence file, and forbids cloud fallback. A multi-GPU server profile changes device discovery/IDs, count, capacity and workers without source edits.

Document the semantics of automatic device selection, invalid/duplicate GPU IDs, count/ID mismatches, per-worker residency and backend-specific sharding. A worker pool is not model parallelism. Configuration contains only project-local secret-file paths, never secret values. Python loads the value only inside the service that needs it according to [the opaque secret policy](../.secrets/README.md).

Provide all relevant size, precision, timeout, seed, reference, token, download, queue and storage settings; do not hide additional operational constants in source. Changes to the configuration schema require documentation and regression tests. See [model storage](../docs/model-storage.md) and [GPU execution](../docs/gpu-execution.md).
