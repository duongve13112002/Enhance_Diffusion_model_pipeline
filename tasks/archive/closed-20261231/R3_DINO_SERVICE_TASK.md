> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-DINO-SERVICE attempt 1

## Task brief

- Task/role: authorized high-risk implementation; PM owns integration and two fresh reviews. Requested GPT-6.1 Sol/high; runtime model identity is not independently exposed.
- Objective: independent production DINOv2/v3 image-embedding service; CPU/source scope in this attempt. No skill was needed.
- Constraints: canonical read-only `.venv`, checkout import origin, local temp/cache, no installation/network/GPU/production weight loading/Git writes/PM-owned document edits. Tiny random real config/model CPU evidence is labelled.
- Research gate: all four PM inputs read fully; installed model/config/processor and torch sources, embedding patterns, eight manifests only, and pilot `git show b8507fe` / `6bda5a3` read before runtime edits. No merge.
- Test execution: initial slot-limiter launch refused writing its lock outside this worktree. Latest explicit PM answer authorizes direct Codex tests, one command at a time, at most two workers. No silent bypass.

### Configuration impact

Recorded before runtime edits using the task template. Additive `RuntimeSettings.dino`, strict `DinoSettings`/`DinoApiSettings` in `config.py`, standalone `service_profile: dino`; dev/H200/example profiles. Model/artifact identity, precision/evidence, TF32, attention/pooling/output, preprocessing, devices/workers, admission/batching/deadlines, RAM/VRAM/staging/CPU, image bounds, paths and drain lifecycle are required fields. Shared GPU-lease and TLS/key types apply. No generation geometry/steps/guidance/strength/seed or remote provider: deterministic image embeddings from offline local artifacts. No acquisition/retries or warm pool. Initial dev DINOv2-small is PM-pending quality selection; configured bf16 fails if unsupported. All profiles retain batch >=2.

## Fix round 1 — Configuration impact (before runtime edits)

PM triage C-F1..4/G-F4/N1: retain the 43 DINO and 16 listener settings and all values, move dev/H200 blocks to standalone `configs/services/dino-dev-8gb.example.yaml` and `dino-h200.example.yaml`; keep the general example. Correction profiles regain their pre-DINO identity. Validate `max_batch_size` against the worst-case activation estimate using configured preprocessing/patch tokens/family and RAM or per-worker VRAM. Construct only in fp32, then cast to configured dtype; precision, threads and GPU discovery get consumption tests. DINO listener joins owned diagnostics and loopback test-security validation. Immediate drain remains mandatory; N4 migration and evaluation harness remain separate scope. No new deployment setting or external API; research reuses the initial table and rechecks installed Transformers initialization contexts and Torch Module.to before changes. No PM-owned files or rejected APIs change.

## Bounded follow-up — Configuration impact (before runtime edits)

PM F1/R1/RM1/RM2: no value/profile/identity pin changes and no qualified evidence manifest edits. Keep the 43-field shared structural DTO and 16-field listener schema/security, move all DINO semantic validation and RAM/activation helpers into `dino_settings.py`, and use its validated loader in DINO launch/smoke/diagnostics and its class at direct service boundaries. Shared config must import no DINO module, including conditionals/type-only imports. Give DINO a dedicated diagnostic entry; the shared CLI refuses its command while retaining correct listener selection and loopback security. Add exclusive RAM/VRAM budget and processor-mode tests. No new deployment setting; all moved rules retain original profiles, overrides/refusals and literal classes. Research: project import-closure traversal, config/service loader/diagnostic call chain, installed Pydantic model_validate/model_copy and stdlib dataclass replace; retain prior model/precision research and do not repeat the closed dtype probes.

## Initial completion report (historical; fix round below is authoritative)

Implementation complete and ready for CPU/source independent review; five profile/inventory regressions fixed. Nine inherited failure/teardown cases reproduced on the base and remain PM residuals. No live GPU or quality acceptance.

### Research evidence

Installed paths are relative to canonical `.venv/Lib/site-packages`; project paths are relative to this checkout. Research preceded runtime edits; new construction-lock research preceded that fix.

| Question | Source and version | Read | Finding | Class |
|---|---|---|---|---|
| DINOv2 classes/outputs | transformers 5.17.0 `models/dinov2/configuration_dinov2.py:25-87`; `modeling_dinov2.py:57-112,203-225,389-394,435-479` | raw | Dinov2Config/Model; patch interpolation; CLS prefix and pooler after norm; eager/registered attention dispatch | source-verified |
| DINOv3 classes/outputs | transformers 5.17.0 `models/dinov3_vit/configuration_dinov3_vit.py:25-112`; `modeling_dinov3_vit.py:60-90,153-200,294-326,454-459,508-550` | raw plus supplied report | DINOv3ViTConfig/Model; four registers; float32 RoPE; CLS after norm; gated S+; eager/sdpa | source-verified |
| Processors | transformers 5.17.0 `models/bit/image_processing_bit.py:26-42`; `models/dinov3_vit/image_processing_dinov3_vit.py:34-86` | raw | v2 artifact overrides BiT defaults; v3 rescale/bilinear antialiased resize/normalize; native disables resize/crop | source-verified |
| Loader contract | transformers 5.17.0 `modeling_utils.py:3819-3831,3894-3899`; `utils/loading_report.py:156-194` | raw | local_files_only/cache_dir/use_safetensors/weights_only/output_loading_info; exact four info keys must all be empty | source-verified |
| Precision/CUDA release | torch 2.14.0+cu130 `cuda/__init__.py:231-267,1271`; `cuda/memory.py:174-234,381,525-590,847`; `backends/cuda/__init__.py:159-213`; `backends/cudnn/__init__.py:159-206,236-242` | raw | native bf16 including_emulation=False; device sync, allocator fraction/metrics/peak, free memory query, explicit TF32 readback; cuBLAS cleanup symbol prerequisite | source-verified |
| State/device/inference | torch 2.14.0 `nn/modules/module.py:1259-1294,2535-2558,2916`; `autograd/grad_mode.py:213-237` | raw | Module.to mutates parameters; eval disables training; strict/assign state clone detaches mmap; inference_mode is thread-local | source-verified |
| Float32 pooled normalization | NumPy 2.5.3 `linalg/_linalg.py:2599-2616`; tiny-model tests | raw plus CPU experiment | vector norm with axis/keepdims and float32 arrays; finite/epsilon/shape guard; outputs compared with actual tiny random model states | source-verified / experiment |
| Concurrent construction | transformers 5.17.0 `modeling_utils.py:222-242,3733` | raw plus CPU context test | local_torch_dtype changes process-wide default; initial construction-only lock does not protect peer preprocessing; fix round uses fp32 construction plus explicit cast | source-verified / experiment |
| Existing batching/lifecycle | `managed_embeddings.py:287-361,466-591`; `embedding_gemma2_backend.py:321-324,663-681` | raw | lazy admission, windows, detached futures, owned drain and executor/device; DINO adds resolution keys | source-verified |
| HTTP/security/leases | `embedding_server.py:173-237,525-637`; `service_boundary.py:74-170`; `gpu_lease.py:243-283`; `owned_service_events.py` | raw | shared bounded request/response/listener ownership, receiver key/TLS and cancellation-safe OS lease | source-verified |
| Discovery/smoke | `resource_envelope.py:172-180,379-395`; existing bounded nvidia-smi adapter; DINO smoke | raw | host/device inventory uses integer IDs; visibility remapping refuses. Future driver query and live smoke are not_run | source-verified / not_run |
| Artifact authority | Eight local `.artifact-manifest.json` files, manifest-only reads; `git show b8507fe` and `6bda5a3` N4 verification | raw | pinned repo/revision/file sizes/hashes; originals have platform=null and no licence field; licence recorded separately from PM metadata | source-verified / documented |
| Processor intermediate/scratch | transformers 5.17.0 `image_processing_backends.py:205-249,279-341`; `image_transforms.py:284-310` | raw | shortest edge256 produces floor(256*long/short), before crop; rescale/normalize buffer lifetimes require explicit scratch; no tensor allocation before intermediate cap | source-verified |
| Product limits/precision | All four PM inputs; decisions179/181/188/190d/194b; latest PM chat answer | raw | patches base64 LE f32, pooled floats; FP16 per-variant max drift<=1e-3 vs fp32 TF32-off; DINOv3 internal/research; depth16; batch1 needs>=2 effective workers | documented |

### Design as built

Fail-closed invariant: only the exact approved family/variant/local closure/selected precision can compute. Verification streams each manifest file through name/size/hash checks into owned staging before model load; config and processor closure and strict loading info refuse mismatch. No acquisition or substitute. Catalogue records repository, immutable revision, original manifest hash and licence name/source; original manifests lack licence/platform constraints and remain unchanged. DINOv3 licence body was not re-read; recorded PM metadata is not legal qualification.

Mirrored files: `managed_embeddings.py` (lazy dynamic batching and detached futures), `embedding_server.py` (HTTP byte/admission boundary), `embedding_gemma2_backend.py` (single executor per device), `gpu_lease.py` (host-local OS lease), `service_boundary.py` (receiver key/TLS), `owned_service_events.py` (listener ownership). `b3_cluster_smoke.py` narrows its existing six-service kind to preserve that protocol when the global profile type gains DINO.

One or many explicit devices dynamically take same-resolution batches. Fix round 1 constructs in fp32, guards the default dtype and then casts selected precision while retaining fp32 DINOv3 RoPE. The lock serializes other temporary construction hooks. `test_peer_build_never_changes_preprocessing_dtype` proves exact processor equality during/after a real dtype context with a labelled loader and both reduced precisions; the initial constructor-only test proves exclusion between constructors, not inference safety. Gate-based double tests show simultaneous workers, including batch1. Batch1 additionally preloads every selected worker through an owned barrier before any inference; a delayed/busy peer cannot cause silent single-worker execution. Snapshot includes current ready_worker_count separately from discovered topology. Configured 1+1 and discovered 2->1+batch1 refuse with both field names. Capacity reports configured/effective devices/counts, maximum parallel images and evidence class under lifecycle/service-info or structured refusal. CPU is one fp32 worker with batch>=2. BF16 requires native support on every selected device. FP16 requires hash-bound per-variant drift evidence<=1e-3 against fp32 TF32-off. Eager/sdpa only; other kernels and dedicated host-set mode refuse.

Models load on demand; request cancellation/deadline detaches the future while retaining physical compute and admission. Recheck eligibility after loading. At global queue/compute drain, drop model/processor/storage references, synchronize, clear cuBLAS/cache, verify allocator baseline, trim host pages, then release leases. No cleanup overlaps another worker's inference. Cleanup failures retain ownership and latch refusal; unsafe load/compute failures drain and latch unavailable until restart. Lease contention preserves gpu_lease_conflict/service_busy, unloads, and allows a later request to retry after drain. Close retains native work even beyond deadline/cancellation. Caches/temp/compiler paths and offline flags are scoped by `dino_environment`; CPU state cloning detaches safetensors mmap handles before staging deletion.

API `dino-v1`: image-only `/v1/embeddings` accepts exactly one input/messages form, exact model/dimensions, bounded still-image data URIs. Pooled normalized CLS/configured mean is float32 JSON; raw patches exclude registers and are base64 little-endian float32 with shape/dtype/grid/token headers. Streaming body, parser depth16, decoded geometry/patch count, queue/request and response estimates are bounded before compute; serialized response also checked. Structured errors hide raw payloads. Real lease exception classes map to gpu_lease_conflict/service_busy rather than setup_refused; these transient refusals recover after drain. Peer-load failures wait for all owned operations before cleanup. `/v1/service-info` reports identity/precision/licence/capacity/lifecycle with live_qualified=false. CLI module uses shared listener/TLS ownership; remote bind requires HTTPS/key. Smoke script is documented, create-exclusive, environment-bound, fail-fast and not run.

Additional safety tests: `test_processor_panorama_refused_before_backend`, `test_processor_intermediate_geometry_property`, `test_batch_one_requires_peer_load_before_inference`, `test_batch_one_peer_refusal_never_runs_single_worker`, `test_lease_contention_recovers_after_drain`, `test_backend_preserves_lease_error_code`. DINOv2 shortest-edge resize area is bounded before tensors using max(max_image_pixels,256 squared); native scratch uses its patch-token pixel cap. DINOv3 fixed resize remains unchanged.

### Pre-mortem test table

All 19 supplied attacks are tracked. Evaluation rows explicitly separate service-boundary tests from later evaluator tests.

| Attack | Tracked test | Evidence/qualification |
|---|---|---|
| IB-01 | `test_identity_closure_refusals; test_all_variant_closures` | synthetic closure refusal |
| IB-02 | `test_manifest_digest_refuses_semantic_equivalent_tampering; test_corrupt_file_refused` | synthetic byte authority |
| IB-03 | `test_v3_140_geometry_refused_before_loading; test_geometry_property` | CPU validation |
| IB-04 | `test_tiny_random_real_models_registers_cls_and_mean` | tiny random real models |
| IB-05 | `test_identity_closure_refusals[rope_theta/layerscale_value]` | synthetic closure refusal |
| IB-06 | `test_missing_pooling_is_refusal; test_tiny_random_real_models_registers_cls_and_mean` | required pooling and real random output |
| IB-07 | `test_processor_drift_refused; test_config_refusals[rgb_mean/rgb_std]` | artifact normalization refusal |
| CL-01 | `test_microbatch_and_resolution_buckets` | CPU scheduler double |
| CL-02 | `test_microbatch_and_resolution_buckets; test_geometry_property` | no padding or mixed shapes |
| CL-03 | `test_cancellation_detaches_one_of_four; test_deadline_detaches_and_later_request_survives` | CPU owned-future tests |
| CL-04 | `test_cuda_release_sequence_with_labelled_double; test_cleanup_failure_latches_and_keeps_owner` | CPU CUDA API double; GPU release not_run |
| PP-01 | `test_http_refusals` | ASGI contract |
| PP-02 | `test_body_limit_and_json_depth` | ASGI byte/depth refusal |
| PP-03 | `test_missing_cleanup_symbol_refused_before_artifacts; test_discovery_reduces_two_workers_to_one_refuses_batch_one` | API double; actual Windows/Linux CUDA not_run |
| NU-01 | `test_fp16_requires_recorded_variant_drift; test_config_refusals[dtype]` | PM override: conditional recorded drift admission, no FP16 run |
| NU-02 | `test_tf32_readback_toggle_with_labelled_api_double` | readback double; quality drift not_run |
| EV-01 | `test_evaluation_control_fields_refused[evaluation_labels]` | service refuses evaluator fields; evaluator balance test not_run, later task |
| EV-02 | `test_evaluation_control_fields_refused[dataset_split]` | service refuses split authority; evaluator dedup test not_run, later task |
| EV-03 | `test_evaluation_control_fields_refused[threshold_digest]` | no cross-family threshold admission; calibration test not_run, later task |

### Configuration audit

D/E/H (after N1 migration) = `configs/services/dino-dev-8gb.example.yaml`, `configs/services/dino.example.yaml`, `configs/services/dino-h200.example.yaml`; every row appears in all three. Required-field deletion is a refusal test per row; approved immutable/single-valued choices have refusal rather than arbitrary override. Combined operational override covers both families. Field bounds remain in shared `config.DinoSettings`; every service semantic `validate_contract`, `activation_bytes` and `admission_ram_bytes` reference below now belongs to `dino_settings.DinoSettings`. `DinoApiSettings`, resolved containment and loopback security remain shared. The bounded follow-up retains this one-row-per-value inventory and all tests. Actual schema below is literal, not a paraphrased invented default.

| Configuration path | Validation | Profiles | Override/refusal test | Literal class |
|---|---|---|---|---|
| `dino.family` | `Literal['dinov2', 'dinov3']; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | artifact-bound |
| `dino.model_variant` | `Literal['small', 'base', 'large', 'giant', 'vits16', 'vits16plus', 'vitb16', 'vitl16']; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | artifact-bound |
| `dino.model` | `str; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | artifact-bound |
| `dino.revision` | `str; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | artifact-bound |
| `dino.dimensions` | `StrictInt; Field(ge=1, le=1536)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | artifact-bound |
| `dino.modalities` | `tuple[Literal['image'], ...]; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_config_refusals / test_every_setting_required` | safety-bound |
| `dino.snapshot_path` | `str; Field(min_length=1, max_length=512)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.manifest_sha256` | `str; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | artifact-bound |
| `dino.dtype` | `Literal['float32', 'bfloat16', 'float16']; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.fp16_proven_safe` | `StrictBool; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_fp16_requires_recorded_variant_drift; test_config_refusals / test_every_setting_required` | configurable |
| `dino.fp16_evidence_path` | `str \| None; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_fp16_requires_recorded_variant_drift; test_config_refusals / test_every_setting_required` | configurable |
| `dino.fp16_evidence_sha256` | `str \| None; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_fp16_requires_recorded_variant_drift; test_config_refusals / test_every_setting_required` | configurable |
| `dino.allow_tf32` | `StrictBool; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_load_consumes_precision_and_thread_configuration; test_config_refusals / test_every_setting_required` | configurable |
| `dino.attention_implementation` | `Literal['eager', 'sdpa', 'flash_attention_2', 'flex_attention']; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.pooling_mode` | `Literal['cls', 'mean']; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.norm_epsilon` | `StrictFloat; Field(gt=0.0, le=0.01)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.output_format` | `Literal['pooled', 'patch_tokens']; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.preprocessing_mode` | `Literal['processor', 'native']; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.rgb_mean` | `tuple[StrictFloat, StrictFloat, StrictFloat]; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_processor_drift_refused; test_config_refusals / test_every_setting_required` | artifact-bound |
| `dino.rgb_std` | `tuple[StrictFloat, StrictFloat, StrictFloat]; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_processor_drift_refused; test_config_refusals / test_every_setting_required` | artifact-bound |
| `dino.device_ids` | `tuple[str, ...]; Field(min_length=1, max_length=64)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_missing_discovered_gpu_refused_with_microbatching; test_discovery_reduces_two_workers_to_one_refuses_batch_one; test_multiworker_overlap_and_global_drain; test_config_refusals / test_every_setting_required` | configurable |
| `dino.worker_count` | `StrictInt; Field(ge=1, le=64)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_missing_discovered_gpu_refused_with_microbatching; test_discovery_reduces_two_workers_to_one_refuses_batch_one; test_multiworker_overlap_and_global_drain; test_config_refusals / test_every_setting_required` | configurable |
| `dino.cpu_threads` | `StrictInt; Field(ge=1, le=128)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_load_consumes_precision_and_thread_configuration; test_config_refusals / test_every_setting_required` | configurable |
| `dino.max_batch_size` | `StrictInt; Field(ge=1, le=64)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required; test_one_worker_batch_one_names_both_fields; test_multiworker_overlap_and_global_drain; test_discovery_reduces_two_workers_to_one_refuses_batch_one` | configurable |
| `dino.batch_window_seconds` | `StrictFloat; Field(ge=0.0, le=1.0)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.max_queue_depth` | `StrictInt; Field(ge=2, le=4096)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.max_images_per_request` | `StrictInt; Field(ge=1, le=64)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.request_timeout_seconds` | `StrictFloat; Field(gt=0.0, le=3600.0)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.close_timeout_seconds` | `StrictFloat; Field(gt=0.0, le=3600.0)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.idle_timeout_seconds` | `StrictFloat; Field(ge=0.0, le=0.0)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_config_refusals / test_every_setting_required` | safety-bound |
| `dino.unload_when_idle` | `StrictBool; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_config_refusals / test_every_setting_required` | safety-bound |
| `dino.max_ram_bytes` | `StrictInt; Field(ge=1)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_ram_refuses_unadmitted_decoders_and_processor_scratch; test_config_refusals / test_every_setting_required` | configurable |
| `dino.max_staging_bytes_per_worker` | `StrictInt; Field(ge=1)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.max_vram_bytes_per_worker` | `StrictInt; Field(ge=0)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.resource_probe_timeout_seconds` | `StrictFloat; Field(gt=0.0, le=60.0)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.max_image_pixels` | `StrictInt; Field(ge=1, le=67108864)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.max_patch_tokens` | `StrictInt; Field(ge=1, le=65536)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.max_image_bytes` | `StrictInt; Field(ge=1, le=268435456)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.allowed_image_media_types` | `tuple[Literal['image/png', 'image/jpeg', 'image/webp'], ...]; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.cache_path` | `str; Field(min_length=1, max_length=512)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.temp_path` | `str; Field(min_length=1, max_length=512)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.gpu_sharing` | `GpuSharingSettings \| None; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_override_all_operational_settings; test_config_refusals / test_every_setting_required` | configurable |
| `dino.api` | `DinoApiSettings; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_config_refusals / test_every_setting_required` | configurable |
| `dino.api.bind_host` | `str; Field(min_length=1, max_length=253)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_overrides; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.port` | `StrictInt; Field(ge=1, le=65535)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_overrides; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.allow_remote_bind` | `StrictBool; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_remote_tls_and_key_override; test_remote_listener_refuses_plaintext; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.inbound_api_key_file` | `str \| None; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_remote_tls_and_key_override; test_remote_listener_refuses_plaintext; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.tls` | `ServiceTlsSettings; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_remote_tls_and_key_override; test_remote_listener_refuses_plaintext; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.max_request_bytes` | `StrictInt; Field(ge=1, le=268435456)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_overrides; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.max_response_bytes` | `StrictInt; Field(ge=1, le=268435456)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_overrides; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.max_concurrent_requests` | `StrictInt; Field(ge=2, le=1024)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_overrides; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.cleanup_timeout_seconds` | `StrictFloat; Field(gt=0.0, le=600.0)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_overrides; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.server_workers` | `Literal[1]; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_required; test_api_value_refusals; test_api_value_refusals[server_workers-2] (shared scheduler ownership)` | safety-bound |
| `dino.api.server_backlog` | `StrictInt; Field(ge=16, le=65535)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_overrides; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.keep_alive_timeout_seconds` | `StrictInt; Field(ge=1, le=300)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_overrides; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.server_graceful_shutdown_seconds` | `StrictInt; Field(ge=1, le=600)` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_overrides; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.access_log_enabled` | `StrictBool; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_overrides; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.proxy_headers_enabled` | `StrictBool; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_remote_tls_and_key_override; test_remote_listener_refuses_plaintext; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.server_header_enabled` | `StrictBool; required` plus `validate_contract` / `validate_boundary` | D/E/H | `test_api_overrides; test_api_required; test_api_value_refusals` | configurable |
| `dino.api.tls.mode` | shared `ServiceTlsSettings`; remote requires service TLS or explicit trusted proxy | D/E/H | `test_api_remote_tls_and_key_override; test_remote_listener_refuses_plaintext` | configurable |
| `dino.api.tls.certificate_file` | shared path/key loader, mode closure and root containment | D/E/H | `test_api_remote_tls_and_key_override`; selected shared TLS regressions | configurable |
| `dino.api.tls.private_key_file` | shared path/key loader, mode closure and root containment | D/E/H | same as certificate | configurable |
| `dino.api.tls.trusted_proxy_addresses` | shared allowlist; proxy headers require explicit proxy mode | D/E/H | `test_api_remote_tls_and_key_override`; shared boundary regressions | configurable |
| `dino.gpu_sharing.mode` | CUDA requires host_lease; dedicated unsupported; CPU null | D/E/H | `test_override_all_operational_settings; test_config_refusals[gpu_sharing]` | safety-bound |
| `dino.gpu_sharing.lease_directory` | `.tmp` child, resolved containment | D/E/H | `test_override_all_operational_settings`; shared GPU lease regressions | configurable |
| `dino.gpu_sharing.lease_timeout_seconds` | finite positive, fits request deadline | D/E/H | operational override; shared lease regressions | configurable |
| `dino.gpu_sharing.host_service_set` | null with host_lease; no unqualified DINO dedicated role | D/E/H | operational override; shared config refusal | safety-bound |
| `service_profile` / `RuntimeSettings.dino` | additive dino kind; standalone role and absent exclude_if | D/E/H | `test_profiles_load; test_absent_block_preserves_old_serialization`; selected shared config suite | configurable |

RAM audit addition: `DinoSettings.admission_ram_bytes()` is shared by config and loader. It accounts for queued/cancelled-owned RGB, decoded requests before queue admission, ten bytes of processor scratch per RGB element (two uint8 and two float32 buffers), HTTP buffers, and then loader model copies. `test_ram_refuses_unadmitted_decoders_and_processor_scratch` refuses 2.1 GB in native mode with four images/request and accepts the explicit one-image override. H200 RAM is explicitly **64 GiB**, required to cover the worst configured decode/preprocess bounds plus the larger two-worker model closure; actual host availability still refuses at load. Dev/example are explicitly8 GiB. No extra setting or hidden default. Model/driver/framework live memory remains qualification work.

Retained literal inventory (exhaustive categories by role):

- **configurable:** required schema values/defaults declared in the three profiles; explicit smoke CLI selections/paths. All operational consumers reference settings. No source deployment defaults.
- **artifact-bound:** eight immutable repository/revision/hash/dimension/layer/head/patch/gated/licence identities, ImageNet mean/std, RGB channel3, v2/v3 model/processor class names, CLS/register prefix1/5, processor geometry/resample/rescale, closure filenames and keys, supported Torch/Transformers source versions.
- **protocol-bound:** dino-v1/fp16-record/smoke schema tags, endpoints/JSON fields/error HTTP codes, float32/LE/base64 representation, enum grammar/strict parser ranges, depth16, digest lengths, base64 arithmetic, fixed wire dimensional cap1536, bounded metadata reads.
- **safety-bound:** offline/local-only/safetensors/strict loading, no substitution/padding/acquisition, one listener process, one executor/device, fp32 default preprocessing, exclusive construction hooks and fp32 DINOv3 RoPE, no warm residency, no dedicated unqualified role, queue/accounting math, native bf16, fp16 drift1e-3, zero allocated/baseline reserved cleanup, processor scratch factor10 (two uint8 and two float32 buffers), resource headroom, create-exclusive output, ownership before cancellation/cleanup, subprocess output cap.
- **test-only:** labelled dummy images/bytes/manifests/config injection/API doubles/tiny random seeds/shapes/gates/short timeouts. **defect:** no intentionally retained defect literal.

### Checks and mutants

| Check | Exact outcome | Receipt |
|---|---|---|
| Initial required slot limiter | PermissionError before pytest; zero tests; latest PM Codex exception authorized direct execution | `pytest-first.txt` |
| First focused development run | 191 passed / 1 failed: JSON fixture used depth20 with shared parser32; corrected DINO-specific protocol cap16 | `pytest-focused.txt` |
| Focused prior snapshot | 192 passed in 12.32s | `pytest-focused-final.txt` |
| Config/embedding imports, parallel phase (`-n 2`) \| 9503 passed, 12 failed, 53 skipped, 2 warnings in 1635.52s; five delta failures subsequently fixed; seven reproduced unchanged on baseline \| `pytest-regression.txt` |
| Final DINO + six additional embedding files + changed goldens/example inventory | **685 passed**, 1 warning in 87.36s; includes **211 DINO tests** | `pytest-final.txt` |
| PP-03 final test-only delta | **1 passed in 0.99s**; final DINO count212; no runtime or mutant-target change | `pytest-prerequisite.txt`, `post-mutant-test-delta.json` |
| Serial lifecycle phase (one process) | 95 passed, 1 failed, 5 skipped, 9567 deselected, 2 warnings, 1 teardown error in 61.20s | `pytest-serial.txt` |
| Copied eee5738 baseline for seven unrelated failures | **7 failed in 5.03s**, same wrong results; runtime/test file hashes equal baseline | `pytest-baseline.txt`, `baseline-evidence.json` |
| Copied baseline for serial findings | **1 failed, 1 passed, 1 teardown error in 1.63s**, same results; unchanged sources | `pytest-serial-baseline.txt`, `serial-baseline-evidence.json` |
| Copied mutant baseline | **22 passed**, 189 deselected in 11.51s | `mutant-baseline.txt` |
| Targeted mutants | **10/10 killed**, each tracked failure inspected; source mutations only in copied tree | `mutation-results.json`, `mutant-M1.txt` through `mutant-M10.txt` |
| Final RAM-budget/config/profile delta | **303 passed / 1 fixture failure** in 95.75s; prerequisite double needed the higher two-worker RAM allowance. Corrected fixture: **1 passed in 1.04s**; final DINO coverage213 tests | `pytest-budget-final.txt`, `pytest-prerequisite-final.txt` |
| M10 RAM admission mutant | **1 copied baseline passed**, mutant killed by DID NOT RAISE | `mutant-M10-baseline.txt`, `mutant-M10.txt` |
| Final owned DINO/config/profile tests | **312 passed in 80.49s**; **221 DINO tests**, all passing; includes final resize/RAM/lease and peer-readiness changes | `pytest-final-owned.txt` |
| Final M10 replay (changed target) | **1 baseline passed in 2.13s**, **1 mutant killed in 1.02s**; M1-M9 target blocks unchanged, no redundant replay | `m10-run-final.txt`, `m10-source-manifest.json` |
| Ruff | `All checks passed!` \| `ruff-final.txt` |
| Ruff format --check | **`545 files already formatted`** (exact complete output) \| `format-final.txt` |
| Mypy --platform win32 | `Success: no issues found in 204 source files` \| `mypy-win-final.txt` |
| Mypy --platform linux | `Success: no issues found in 204 source files` \| `mypy-linux-final.txt` |

All receipts above are under `.tmp/dino-a1/`. Not a green full-regression claim: the nine baseline cases below remain for PM triage. The five DINO-caused failures are fixed and rechecked. Digest evidence removes only `dino` and reproduces old dev/H200 pins exactly; new pins bind the intentional additions (`profile-digest-delta.json`). Other profile/gate pins are untouched. This does not rebind model/evaluation qualification evidence.

| Baseline residual case | Observed result / cause |
|---|---|
| `test_private_flux_evaluation::test_development_and_evaluation_profiles_order_flux_before_sdxl[configs/dev.yaml-order0]` | Old test expects FLUX-first; base dev selects Qwen-first |
| `test_private_flux_evaluation::test_production_composition_selects_flux_first_only_with_current_evidence` | Two callbacks do not cover base's three configured routes |
| `test_qwen21_capacity_one::test_cli_selects_a_capacity_one_listener_by_its_local_services_key` \| Existing CLI requires a worktree-local `.venv`; brief requires canonical read-only `.venv` |
| `test_qwen_prompt_preflight::test_qwen_route_budget_counts_every_ordered_reference` | Exact-reference double refused by unchanged budget path |
| `test_qwen_prompt_preflight::test_registration_and_import_count_the_exact_reference_sizes` | Same unchanged reference-budget refusal during registration |
| `test_weellm_runtime_pin::test_installed_weellm_distribution_is_the_pinned_git_build` | Installed WeeLLM provenance does not match baseline's approved revision; no install attempted |
| `test_correction_runtime::test_configuration_factories_consume_non_default_operational_values` | Fixture deadline1120 cannot cover base Qwen startup/request/support/cleanup |
| `test_flux2_private_http::test_windows_venv_launcher_and_real_child_share_the_owned_job` \| Worktree-local `.venv` missing; no child launch reached |
| `test_gpu_lease::test_sam_service_keeps_the_lease_when_unload_fails` | Assertions pass, but deliberately retained parent OS lease causes WinError32 on fixture teardown; parent exits, releasing handle. Exact test-owned leftover removed after process exit |

The broad run emitted a 60-second faulthandler trace inside an inherited Hypothesis authorization state machine (`correction_jobs._validate_open_database`, `reviewed_authorizations`); execution continued and completed. No worker crash/hang was retried away. The first copied-baseline selector accidentally normalized `/` inside a parametrized ID; no tests ran (exit4), then corrected selectors preserved IDs (`pytest-baseline-selection-error.txt`).

| Mutant | Changed invariant | Tracked detection |
|---|---|---|
| M1 | Ignore manifest SHA | Semantic-equivalent tampering accepted: DID NOT RAISE |
| M2 | Ignore model file SHA | Corrupt same-size safetensors accepted: DID NOT RAISE |
| M3 | Use v2 prefix for v3 | Register/shape contract fails; wrong-family sibling refusal also lost |
| M4 | Relax FP16 drift to1e-2 | Drift0.002 wrongly admitted: DID NOT RAISE |
| M5 | Remove resolution key | Mixed-resolution batch observed |
| M6 | Force batch limit1 | Non-sequential micro-batching assertion fails |
| M7 | Remove cleanup fault latch | Cleanup refusal assertion fails |
| M8 | Ignore nonempty loading info | Missing-key setup wrongly admitted: DID NOT RAISE |
| M9 | Remove construction lock | Second real dtype context enters while first owns it |
| M10 | Omit unadmitted decoders from RAM | Insufficient 2.1 GB native profile wrongly accepted |

Actual reproducible command forms (`PY` is the absolute canonical interpreter, `ROOT` the absolute checkout, `COPY` the absolute owned copy):

```text
PY -B -c <assert image_correction import origin equals ROOT/src/image_correction>
PY -B -m pytest <absolute test-selection.txt test paths excluding the two DINO files> -o pythonpath=ROOT/src --basetemp=ROOT/.tmp/dino-a1/pytest-regression -q -n 2 -m "not serial_lifecycle" -p no:cacheprovider -o faulthandler_timeout=60
PY -B -m pytest <same absolute paths> -o pythonpath=ROOT/src --basetemp=ROOT/.tmp/dino-a1/pytest-serial -q -m serial_lifecycle -p no:cacheprovider -o faulthandler_timeout=60
PY -B -m pytest <absolute paths to both DINO tests, auto_reference_off_golden, auto_reference_a9, wp12_service_profiles and additional-selection.txt> -o pythonpath=ROOT/src --basetemp=ROOT/.tmp/dino-a1/pytest-final -q -p no:cacheprovider -o faulthandler_timeout=60
PY -B .tmp/dino-a1/prepare_baseline.py
PY -B -m pytest <absolute baseline-selection.txt node IDs> -o pythonpath=COPY/src --basetemp=COPY/.tmp/pytest-run -q -p no:cacheprovider -o faulthandler_timeout=60
PY -B -m pytest <two serial baseline node IDs above> -o pythonpath=COPY/src --basetemp=COPY/.tmp/pytest-serial-baseline -q -p no:cacheprovider -o faulthandler_timeout=60
PY -B .tmp/dino-a1/prepare_mutation_plan.py
PY -B .tmp/dino-a1/run_mutants.py
PY -B .tmp/dino-a1/run_m10.py
PY -B -m ruff check src tests scripts
PY -B -m ruff format --check src tests scripts
PY -B -m mypy --platform win32 --cache-dir .tmp/dino-a1/mypy-win
PY -B -m mypy --platform linux --cache-dir .tmp/dino-a1/mypy-linux
```

Mutation evidence binds `.tmp/dino-a1/mutation-source-manifest.json`; the later appended PP-03 test is byte-proven as the sole test delta and passes separately. The final RAM helper changes different config/backend lines; M1-M9 anchors/target tests remain unchanged, their relevant live CPU tests pass again, and M10 covers the final RAM term without redundant old-mutant replay. The mutation runner captures exact focused selectors/commands from its plan, first asserts copy origin and passes its baseline, then mutates/restores one file at a time. The separate final M10 runner has its own passing baseline and current frozen source receipt. Baseline copies export only changed source/profile/golden files from `git show eee5738:<path>`; tested unrelated dependencies are byte-identical by evidence hash. Test commands ran sequentially; no GPU/provider/download/real-weight operation occurred.


Command bindings: canonical interpreter = D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe; checkout ROOT = D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-dino-service. AST direct config/embedding import sweep found zero uncovered files (import-selection-audit.txt).

Commands use canonical interpreter, `-B`, PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONFAULTHANDLER=1, forward-slash worktree/copy `PYTHONPATH` and pytest `-o pythonpath`, owned TEMP/TMP/basetemps/Hypothesis/cache. Origin asserted before original/copy tests. Direct tests are sequential per latest Codex exception. No full suite.

Git/source checks: branch `r3-dino-service-20261008`, HEAD `eee5738`; 27 scoped changed files, no stage/commit/push or Git writes. Scoped `git diff --check` passed; 20 frozen source/config/test/dependency hashes match; AGENTS.md/CLAUDE.md remain byte-identical. Receipt: `.tmp/dino-a1/git-status.txt`. Self-review covered identity/closure, precision, geometry/wire, admission/batching/topology, cancellation/load/drain/cleanup, security/paths, limits, shared config regressions, docs and every audit row. Construction race fixed; missing-symbol test gap fixed.

### not_run and residuals

- GPU evaluation of **all eight variants**, production safetensors loading, BF16/FP16 numerical drift, memory/VRAM release and throughput on actual Windows/Linux/multiple GPUs: later authorized GPU-batch task, expressly prohibited here.
- Linux execution, standalone live listener/HTTPS deployment, target CPU wheel resolution/installation, provider/network/download calls: unavailable or forbidden; static Linux mypy is not Linux runtime evidence.
- EV-01/02 positive/negative balance/split dedup and EV-03 per-family calibration: later evaluator task; boundary refuses their control fields, no evaluator implemented here.
- Selected test-body skips are individually listed with reasons in `.tmp/dino-a1/not-run-test-rows.txt` and raw receipts (platform privileges, missing optional artifacts, incompatible optional runtime/source profile). No DINO test is skipped; all ten mutants ran.
- Full suite, historic pilot mutants/replays and independent two-agent reviews: outside implementer scope; PM handles integration/reviews. No preservation evidence migration or N4 client integration.
- No live quality winner; initial DINOv2-small pending user review. DINOv3 internal/research licence requires deployment owner review; licence text not re-read.
- Conservative RAM admission is not an RSS hard limit; allocator fraction does not bound driver allocations. Same-user staging tampering is outside process boundary. Uninterruptible native hang requires operator process termination; ownership is never abandoned. Cleanup fault latches unavailable and retains the lease.
- Service-info permanently reports live_qualified=false pending a separately designed qualification authority; no production qualification claim. Optional torchvision absence skips real processor evidence explicitly.

### Exact file list for one PM-owned commit

- `README.md`
- `configs/artifacts/dino-service-catalog.json`
- `configs/dev.yaml`
- `configs/linux-h200.yaml`
- `configs/services/dino.example.yaml`
- `docs/README.md`
- `docs/dependencies-and-environments.md`
- `docs/note/N065-dino-service.md`
- `docs/note/README.md`
- `implementation-notes.md`
- `requirements-dino-cpu.txt`
- `requirements-dino.txt`
- `src/image_correction/b3_cluster_smoke.py`
- `src/image_correction/config.py`
- `src/image_correction/dino_artifacts.py`
- `src/image_correction/dino_backend.py`
- `src/image_correction/dino_capacity.py`
- `src/image_correction/dino_environment.py`
- `src/image_correction/dino_identity.py`
- `src/image_correction/dino_server.py`
- `src/image_correction/dino_service.py`
- `src/image_correction/dino_smoke.py`
- `tasks/R3_DINO_SERVICE_TASK.md`
- `tests/unit/test_auto_reference_off_golden.py`
- `tests/unit/test_dino_artifacts_backend.py`
- `tests/unit/test_dino_service.py`
- `tests/unit/test_wp12_service_profiles.py`

Scratch reports/scripts are ignored and excluded from commit. Source/config/test freeze: `.tmp/dino-a1/source-manifest.json`; scoped Git status/diff and cleanup report retained with checks.

Cleanup: removed all owned test/copy/cache directories and the exact SAM fixture residual; reclaimed at least 1378622180 bytes. No links/junctions traversed; credential directories excluded from size inspection. Only small reports/reproduction scripts remain under `.tmp/dino-a1/`; unproven-ownership root `.ruff_cache` retained. Receipt: `cleanup-report.json`. All command sessions completed; no detached server/worker/test process started by this task remains.

VERDICT: READY for CPU/source independent review. Selected regressions retain nine base-reproduced failure/teardown cases; production GPU/quality acceptance remains not_run.

## Original handoff (superseded by fix round 1)

- **Current status:** ready for CPU/source independent review; local implementation complete, independent and GPU acceptance pending.
- **What was already done:** RAM pre-admission/scratch gap and constructor dtype race fixed; primary-source research, strict configuration/artifact/API implementation, CPU contracts/random-model/failure/concurrency/property tests, targeted copied-tree mutants, static checks and audit.
- **What the next agent must do:** PM scope/config evidence audit; two fresh high-risk reviews; integration-owned checks; later authorized eight-variant GPU/evaluator qualification and default-family decision.
- **What must not be repeated:** downloads/installs/real weight/GPU/provider work, historic pilot qualification, full suite in this worktree, PM-owned Git operations, completed same-byte author checks without a concrete new concern.

## Fix round 1 completion (2026-10-09)

**Result:** accepted PM findings fixed; CPU/source delta ready for PM re-review. Rejected G-F1..3 APIs remain unchanged. Current branch `r3-dino-service-20261008`, review base HEAD `f0cad67331a77df0a2a3d52af2f9f3fb43971940`; no Git writes, commit or push. Initial receipts and the original handoff above describe earlier bytes; this section supersedes their race, profile and verdict claims.

### Research evidence and own sibling sweep

Installed source paths below are relative to canonical `.venv/Lib/site-packages`; read raw. Initial research table remains applicable.

| Class / source | Finding and invariant | Regression / sweep |
|---|---|---|
| C-F1: transformers5.17 `modeling_utils.py:222-242,3733-3756,4263-4284`; `image_processing_backends.py:279-341`; `models/dinov3_vit/image_processing_dinov3_vit.py:54-84` | Owned construction only requests fp32; preprocessing never sees a non-fp32 process default. Nondefault external state refuses. Build lock alone was insufficient. Explicit model precision is applied afterward. | `test_peer_build_never_changes_preprocessing_dtype`: v2/v3 x bf16/fp16, real processors, actual load path, gated labelled loader holding real `local_torch_dtype`; exact equality during/after plus selected parameter dtype. No production weights/GPU. |
| C-F1 siblings: transformers `initialization.py:226-345`; `monkey_patching.py:234-299`; torch2.14 `utils/_device.py:68-126`, `__init__.py:1572-1606`, `overrides.py:2090-2124`, `include/ATen/PythonTorchFunctionTLS.h:11-35`; DINOv2/v3 model sources from initial table | Initialization/tie hooks, registered class patches and linspace wrapper remain construction-exclusive; deployed service registers no patches, kernels, distributed/quantized or remote-code path. Peers use neither initialization/tie hooks nor linspace. Meta factory dispatch uses the calling thread's TorchFunctionMode TLS stack; global CURRENT_DEVICE bookkeeping is not read by these processors/forwards. Model attention/config/output recorders are instance state. No seed reset occurs in production loading. | Source sweep: v3 arange/RoPE explicitly fp32; v2 interpolation explicitly fp32 then parameter dtype. Threads/TF32 reapply one process configuration; CUDA fraction/peaks are per device. Environment/temp roots set only at startup. Cleanup at global drain. Existing overlap/drain tests retained. |
| Cast sibling: torch `nn/modules/module.py:966,1036,1259-1294`; transformers `models/dinov3_vit/modeling_dinov3_vit.py:153-197,512,538` | Module.to casts buffers too. Keep the original fp32 non-persistent `rope_embeddings.inv_freq` across parameter cast and device move; restoring from an already rounded buffer is insufficient. | Extended same regression fails before sibling fix (`rope-before.txt`: 1 failed/1 passed), checks fp32 and exact original frequency values for both reduced precisions. |
| C-F2: `config.py` activation helper; `dino_backend.py` pre-allocation guard; `dino_service.py` fault latch | Shared estimate B*(T*T*heads*4+T*dimensions*16), T=patches+CLS+registers; processor patches=(224/P)^2, native configured token cap. Config refuses worst-case B above RAM/worker VRAM. Only typed pre-allocation refusals recover per batch; compute/peak/OOM/cleanup errors still latch. Estimate is not measured RSS or a driver-memory guarantee. | `test_activation_budget_rejects_worst_case_batch`: CPU/CUDA-budget doubles x both families, refusal and batch override. `test_precompute_refusal_does_not_fault_service`: actual guard/processor/tiny random forward, deliberately reduced backend budget, then healthy HTTP and small request and clean close. `test_compute_resource_failure_still_latches`. |
| C-F3: load consumer, effective capacity | Never ignore a selected GPU for batch>=2; consume allow_tf32 and cpu_threads exactly. | Missing discovered GPU with torch reporting both IDs refuses before artifacts/lease; retained batch1 discovery refusal and worker overlap tests. Both TF32 values and 3/7 CPU threads asserted at the staging boundary with labelled API doubles. Three former surviving mutants killed. |
| C-F4: owned diagnostics and loopback validator | Select dino.api and dispatch the existing DINO module main, not nonexistent CLI command. Include DINO in strict test listener inventory. | Own listener + launcher regressions; loopback siblings plaintext, remote, trusted proxy and missing key all refused. No listener was started. |
| G-F4: staging exception boundary | Cleanup first; preserve fixed DinoError code in a fresh redacted error, unexpected exceptions remain setup_refused; cleanup failure retains ownership. | fp16_unqualified/resource_unavailable/unexpected before staging and after copy (6 rows); existing corrupt/staging/cleanup tests retained. |
| N1: standalone profile migration | All 43 service + 16 listener values unchanged; correction profiles omit DINO and regain their original canonical hashes. No correction client was introduced. | `test_profiles_load`; `test_correction_profiles_have_no_dino_binding`; existing off-mode golden pins restored and pass; `profile-move-evidence.json` verifies both dictionaries against saved pre-edit values. |

### Configuration audit delta

The **59 top-level and nine nested audit rows above now refer to D/E/H standalone profiles**, one row per moved value. Validation, literals and non-default/refusal tests are retained; no deployment values changed. Corrections to consumption test names are applied in those rows. These additional rows cover changed behavior:

| Path / behavior | Validation and consumer | Profile | Override / refusal evidence | Literal class |
|---|---|---|---|---|
| dino.dtype | fp32 build; selected parameter cast; native bf16/recorded fp16 rules retained; default-dtype guard | D/E/H | peer-build regression bf16/fp16; existing fp32 and drift record tests | configurable; fp32 preprocessing guard safety-bound |
| DINOv3 RoPE dtype | installed architecture explicitly fp32; original buffer preserved | D/E/H via family | same peer-build regression, both reduced precisions | artifact-bound |
| max_batch_size | shared worst-case activation estimate within configured budget | D/E/H | activation budget refusal; explicit smaller-batch acceptance; processor profiles load | configurable |
| max_patch_tokens / preprocessing_mode | owned validation uses native cap or approved 224 processor geometry | D/E/H | `test_activation_refusal_discriminates_budget_and_processor_geometry` (both families, native/processor, CPU/CUDA budgets, exact boundary); existing geometry tests | configurable;224 artifact-bound |
| max_ram_bytes / max_vram_bytes_per_worker | owned validation selects RAM only on CPU and per-worker VRAM on CUDA; per-batch pre-allocation refusal | D/E/H | `test_activation_refusal_discriminates_budget_and_processor_geometry`: RAM-only or VRAM-only exceeds, admission fits; exact-boundary override; recovery/latch tests retained | configurable; estimate4/16 safety-bound |
| device_ids / worker_count | exact effective topology after discovery | D/E/H | missing inventory GPU with batch2; discovery2->1+batch1; parallel double overlap | configurable |
| allow_tf32 / cpu_threads | read back precision flags and thread argument at load consumer | D/E/H | both TF32 values and 3/7 threads; invalid-field tests retained | configurable |
| dino.api listener / loopback_test_security | correct listener; loopback IP/service TLS/key/no proxy required in test mode | D/E/H | own listener and four refused listener siblings; valid TLS test shape accepted | configurable; test security closure safety-bound |
| service_profile / RuntimeSettings.dino | standalone dino role and required block; absent correction block excluded | D/E/H | all three profiles load; missing block refused; no-DINO correction test and original hashes | configurable |
| staging refusal reason | known DinoError fixed code retained, unknown ->setup_refused | D/E/H | six pre/post-copy error rows and cleanup regressions | protocol-bound |

Root common schema/profile labels follow existing standalone examples; no acquisition or diagnostic behavior added. Named fixed wire codes/CLS offsets retain existing classes. New gate timeout/seed/API-double budgets/type casts are test-only. No intentionally retained defect literal.

### Checks (one pytest command at a time, direct Codex exception)

Receipts/scripts below are under `.tmp/dino-f1/`. `run_check.py` binds canonical interpreter, forward-slash source PYTHONPATH and pytest override, local TEMP/TMP/basetemp/Hypothesis/cache, disabled user site/bytecode, faulthandler; it removes ANTHROPIC_BASE_URL by name and asserts import origin. Copied runner does the same. Exact selectors and commands are in these small scripts; `-n 2` focused, `-n 0` mutants.

| Check | Exact result / scope | Receipt |
|---|---|---|
| Before runtime fixes, tracked regressions | 17 failed,4 passed; failures match dtype, activation config/latch, staging codes and DINO diagnostic/security defects | before.txt |
| First focused run | 289 passed,1 failed: test-only Windows path normalization expectation corrected | after.txt |
| RoPE tracked regression before sibling fix | 1 failed,1 passed, observed bf16 frequency buffer | rope-before.txt |
| Final focused five files | **292 passed in 16.77s**, includes all three DINO test files; contracts, failure, overlap/lifecycle, properties, all profiles and correction golden hashes | final-typed.txt |
| Related diagnostic + loopback validation selection | **73 passed,1 skipped in 23.39s**; three live socket tests deselected; symlink skip WinError1314 privilege | boundary.txt |
| Final copied baseline | **26 passed in 14.88s** with copied import origin | copy-baseline.txt / copied-manifest.json |
| Final targeted mutants | **10/10 killed**, normal pytest assertion failures; no crash/hang | mutation-results.json, M1..M10.txt |
| Ruff changed Python files | All checks passed! | ruff-final-typed.txt |
| ruff format --check changed Python files | **Exact stdout: `9 files already formatted`** | format-final-typed.txt |
| Mypy changed nine Python files, win32/linux | `Success: no issues found in 9 source files`; strict selected files with `--follow-imports=silent`, test helper MYPYPATH supplied | mypy-selected-win.txt / mypy-selected-linux.txt |
| Regular-follow source-only mypy (earlier source snapshot) | `Success: no issues found in 5 source files`, both platforms | mypy-win.txt / mypy-linux.txt |
| Expanded mypy test-import diagnostic | Initial60 test annotation errors fixed; final regular-follow run leaves3 diagnostics in unchanged imported test_correction_gate/prompt_token_fakes, outside delta | mypy-tests.txt / mypy-all-final.txt / imported-type-debt.json |
| Git/config/source audit | diff check; two moved dictionaries exact; original correction hashes; 17 intended files; no PM-owned edits or commit | profile-move-evidence.json / final-source-manifest.json / git-final.txt |

Changed tests now type the backend Sequence contract, narrow optional key access, explicitly label dynamic library/API doubles and preserve actual runtime assertions. Required selected-file mypy checks no imported fixture bodies; expanded-import debt is disclosed, not presented as green. Imported test files and the affected runtime contracts are byte-identical to review HEAD (receipt above).

| Mutant | Target and observed wrong result | Focused regression |
|---|---|---|
| M1 | reduced build dtype: process default non-fp32;4 failed | peer-build |
| M2 | lose original fp32 RoPE buffer:2 failed,2 passed | peer-build |
| M3 | omit activation config guard:4 failed (DID NOT RAISE) | activation-budget |
| M4 | latch pre-allocation refusal:1 failed | precompute-recovery |
| M5 | ignore missing discovered GPU:1 failed (wrong setup_refused rather than capacity_unsupported) | missing-discovered-GPU |
| M6 | force TF32 false:1 failed,1 passed at consumer | precision/thread-consumption |
| M7 | force CPU threads1:2 failed at consumer | precision/thread-consumption |
| M8 | omit DINO test listener:4 failed (DID NOT RAISE) | loopback-listener |
| M9 | mask known staging codes:4 failed,2 passed | staging-code/cleanup |
| M10 | restore service block in correction profile:1 failed | no-DINO-correction-binding |

All mutations affected only copies. Development M1/M2 receipts on earlier cast bytes are superseded by final matrix; replays were justified by changed cast/test code. Remaining final anchors and source/test files bind `copied-manifest.json`; no redundant historic pilot mutant replay.

### not_run, residuals and stale scopes

- G-F5: SPEC idle timeout range0..600 conflicts with section8 immediate drain and no approved warm-pool budget. Retain zero-only refusal; PM question: should SPEC narrow to0, or should a separately approved warm-residency profile/task be designed? Changing it here would add unapproved lifecycle semantics. Existing nonzero refusal is tested.
- G-F6: N4 migration/HTTP client is a separate task. It changes frozen float64 token/evidence contracts and needs an explicit compatibility/evidence-continuity gate; no migration or preservation claim in this service fix. N1 explicitly leaves correction client binding separate.
- G-F7: EV-01 imbalance/degenerate evaluator, EV-02 split dedup and EV-03 family threshold harness tests are not_run; no evaluator was implemented in this service scope. Boundary refusal tests are not harness evidence. User-owned label expansion and later eight-variant evaluator/GPU batch remain required; no invented ranking or threshold.
- Eight-variant GPU smoke/evaluation, real artifact loads, native GPU bf16/fp16 numerical checks, CUDA memory release/throughput, live listeners/HTTPS/socket tests and Linux runtime: prohibited/unavailable. CPU random models and API doubles are labelled; Linux mypy is static only. No network/download/install/provider call.
- Three deselected live socket tests in test_loopback_test_security: `test_two_loopback_listeners_keep_dummy_keys_isolated_during_overlap`, `test_loopback_tls_verifies_ca_hostname_and_key_without_plaintext`, `test_loopback_tls_rejects_expired_leaf`. One symlink row skipped for Windows privilege. Other test modules/full suite and the nine already base-triaged regressions not rerun: delta scope/no redundant verification.
- Three imported test typing diagnostics retained outside the17-file delta: FluxPromptContract literal in prompt_token_fakes:35; correction test compose override:269 and missing annotation:395. Selected-file checks pass. No runtime type error retained.
- Initial correction config hashes8ebbb.../c2bd... and additions-era authorizations are stale; restored a44f.../c3ef... match pre-DINO canonical pins. DINO block values/identity choices remain unchanged. Source-bound service/GPU/HTTP qualification reports must be audited by PM for config/backend/diagnostic changes; restoring config hashes does not requalify source, GPU or N4 evidence. No reports rebound.
- Initial task/source manifests/checks, original review verdicts and earlier mutant cast snapshots are historical. Final fix manifest and receipts own current CPU/source claims. Independent delta re-review remains pending.

Cleanup: removed 28 owned test/copy/cache/temp directories; reclaimed at least 765113590 bytes. Only small cited reports/reproduction scripts remain in `.tmp/dino-f1/`; no links/junctions traversed. All started command sessions and owned executor/subprocess work finished; no server/worker/test runner left running. Receipt: `cleanup-report.json`. Final `git diff --check` exit0/no output; protected PM files unchanged, AGENTS/CLAUDE byte-identical. Correction profile files themselves now match eee5738 byte-for-byte after removing an EOF-only blank line (parsed values unchanged, no test rerun needed).

### Exact fix-round file list for one PM-owned commit (17)

- `configs/dev.yaml`
- `configs/linux-h200.yaml`
- `configs/services/dino-dev-8gb.example.yaml`
- `configs/services/dino-h200.example.yaml`
- `docs/note/N065-dino-service.md`
- `docs/note/README.md`
- `implementation-notes.md`
- `src/image_correction/config.py`
- `src/image_correction/dino_artifacts.py`
- `src/image_correction/dino_backend.py`
- `src/image_correction/dino_service.py`
- `src/image_correction/owned_service_diagnostics.py`
- `tasks/R3_DINO_SERVICE_TASK.md`
- `tests/unit/test_auto_reference_off_golden.py`
- `tests/unit/test_dino_artifacts_backend.py`
- `tests/unit/test_dino_service.py`
- `tests/unit/test_dino_fix_round.py`

### Fix-round handoff

- **Current status:** READY for PM CPU/source delta re-review; no GPU/quality acceptance, commit or push.
- **What was already done:** C-F1..4/G-F4/N1 fixed as classes with failing-before regressions, own sibling sweeps, unchanged standalone values, restored correction hashes, final292 tests,73 related passes,10 killed mutants, lint/format/selected typing and audit.
- **What the next agent must do:** review this final17-file delta and three scope residuals; PM handles staging/commit, source qualification scopes and later authorized GPU/evaluator/client work.
- **What must not be repeated:** rejected G-F1..3 API changes; artifact header/closure qualification or nine baseline triages; historic/no-change mutants or full suite; GPU/real weights/network without authorization; PM-owned file/Git edits.

## Bounded follow-up — completion

**Result: READY for PM acceptance of this CPU/source delta.** F1/R1/RM1/RM2 closed without widening or re-hashing qualified evidence manifests. Review base HEAD `6b0749c739d55aac1f6cfdf35fd52cab50bce065`; branch `r3-dino-service-20261008`; no stage, commit or push.

### Research evidence / design as built

| Source / version (raw source read) | Finding | Evidence class |
|---|---|---|
| `test_evidence_hash_scopes.py:156-290,296-302` | Closure visits imports at every AST level, literal importlib calls and module subprocess entries. All five top scopes and six bound scopes must exclude every `dino_*` module. Original scope definitions unchanged. | source + full focused tests |
| `config.py:3997-4044,5513,6195,6826`; `owned_service_diagnostics.py:144-180,222-308` | Shared schema/path/role/loopback validation and resolved credential context can be retained without importing DINO. Generic loading admits only the structural DINO DTO. Optional explicit diagnostic loader preserves shared defaults by lookup at call time. | source + contract |
| Pydantic **2.13.5**, installed `main.py:393-426,694-742`; `version.py:11` | model_copy trusts updates; model_validate validates the mapping. Owned loader first validates a dump, then installs only that validated subtype. Config errors stay redacted. | installed source + six refusal rows |
| CPython **3.12.10** stdlib `dataclasses.py:1540-1590` | replace reconstructs the frozen resolved wrapper, retaining paths, credentials, config path and context. | installed source + equality regression |
| `dino_settings.py:25-189`; `dino_server.py` main; `dino_smoke.py:59-90`; `dino_service.py:54` | Every existing semantic method moved unchanged; direct service reparses the owned class. Server/smoke/diagnostic load semantics before environment, compute or credential preflight. | source + AST preservation + tracked refusal |

Prior Torch/Transformers research remains applicable; no model-building/precision/lifecycle algorithm changed. No GPU/production-weight evidence added.

### Bug classes and sibling sweep

| Item | Fix / invariant | Regression |
|---|---|---|
| F1 | New `dino_diagnostics` depends on shared diagnostics; no shared module imports it. Shared CLI precisely rejects `dino-serve`; DINO entry invokes `dino_server.main` with its own loader. Shared selector still returns dino.api; loopback listener inventory unchanged. | New all-scope isolation test; shared CLI refusal; own launcher/listener tests; invalid identity refuses before preflight; four loopback listener refusal siblings retained. |
| R1 | Shared config has 43 structural fields and no DINO imports; owned subtype contains all identity, normalization, media, topology, precision/drift, deadlines, resource, paths and unload rules. DINO loader preserves resolved context. Direct service revalidates even a structurally loaded/mutated DTO. | Existing complete field deletion/override/refusal/property tests now exercise owned class; six loader identity/normalization/batch refusals; context equality; server/smoke refuse before environment. |
| RM1/RM2 | CUDA activation budget tested independently of host admission/RAM; CPU RAM tested independently of admission. Processor geometry tested with models/batch sizes whose real processor envelope exceeds the budget. Same helpers used at load and validation. | Eight rows: two families x native/processor x CPU/CUDA. Refuse below envelope; exact-boundary override accepts. M1/M2 reproduce both review survivors and kill them. |

Sibling sweep covered conditional/function/type imports in all 11 scopes; all DINO settings consumers; direct vs profile admission; listener/TLS/key selection; DTO/model_copy bypass; both families and both preprocessing/budget branches. No evidence membership or immutable artifact identity changed. Preservation receipt confirms the 43 field definitions, 16-field listener class and all three semantic method ASTs equal review HEAD.

### Configuration audit delta

The 59 top-level and nine nested rows in the primary audit above remain the per-value inventory. All profile bytes/values and literal classes are retained; only semantic validation ownership moved. The two activation audit rows above now cite the discriminating eight-row test.

| Moved validation / retained values | Authority / consumer | Profiles | Override / refusal tests | Literal class |
|---|---|---|---|---|
| family, variant, model, revision, dimensions, manifest_sha256; modalities/media types; rgb_mean/std | Shared structural fields; owned validate_contract artifact/media binding | D/E/H unchanged | existing all-setting override/refusal/deletion; processor drift; six owned loader refusal rows | artifact-bound; image-only safety-bound |
| dtype, fp16_proven_safe/evidence path/hash, allow_tf32, attention_implementation | Owned CPU/precision/evidence/attention closure; backend consumes same settings | D/E/H | existing fp16/override/refusal; precision/thread consumption; required-field rows | configurable; supported-mode refusal safety-bound |
| device_ids, worker_count, max_batch_size, gpu_sharing mode/lease/deadline/host set | Owned explicit topology and lease validation; runtime discovery retained | D/E/H | original batch1/discovery/overlap/missing-GPU tests; override/refusal; owned loader batch1 | configurable; unsupported modes safety-bound |
| request/close/batch/probe deadlines, norm_epsilon, api.cleanup_timeout_seconds | Owned finiteness and cleanup deadline closure; shared listener bounds | D/E/H | operational override, every-setting deletion/refusal, API value tests | configurable |
| max_ram_bytes, max_vram_bytes_per_worker, max_batch_size, preprocessing_mode, max_patch_tokens; image/queue/HTTP caps used in admission | Owned admission_ram_bytes + activation_bytes; backend guards share estimate | D/E/H | eight discriminating activation rows plus exact-boundary override; existing decoder/scratch admission refusals and nondefault overrides | configurable; geometry artifact-bound; estimate/scratch factors safety-bound |
| snapshot_path, cache_path, temp_path, fp16_evidence_path | Owned lexical policy; shared resolved containment retained | D/E/H | existing operational override/path/refusal/escape tests; owned loader unchanged context | configurable; root-only safety-bound |
| unload_when_idle / idle_timeout_seconds | Owned mandatory unload; shared literal zero | D/E/H | existing required/refusal/drain/failure/cancellation tests | safety-bound |
| service_profile, optional dino block; dino.api TLS/key/proxy | Shared role/shape/security; owned loader requires dino role and validated subtype | D/E/H | profile tests use owned loader for all three; wrong kind refusal; API override/loopback refusal tests retained | configurable; listener security safety-bound |
| DINO diagnostic entry / loader callback | Fixed service-kind entry, shared lookup preserved; no deployment value added | same profile passed explicitly | shared CLI refusal, correct own listener/invocation, preflight validation and existing diagnostic tests | protocol-bound entry/error names; safety-bound admission boundary |

Other strict field bounds/settings remain in shared DTO and retain the primary audit tests. New tiny budgets, variants, CLI paths and test sentinels are test-only. No new hidden material default or retained defect literal.

### Checks

Small receipts/scripts are in `.tmp/dino-followup/`; `commands.jsonl` records exact argument arrays, cwd and forward-slash source path. `check.py` asserts original/copied import origins, disables user-site/bytecode, enables faulthandler, sets local TEMP/TMP/basetemp/Hypothesis/Ruff caches and removes ANTHROPIC_BASE_URL by name. Pytest ran sequentially, focused/baseline `-n 2`, mutants `-n 0`. Early mypy checks used the pre-existing worktree cache; helper now redirects future mypy caches into owned scratch. No claim of owning/deleting the prior cache.

| Check | Result | Receipt |
|---|---|---|
| Hash scopes before runtime fix, including new invariant | **18 failed,47 passed**; actual author reproduction (review receipt reported19) | before-scopes.txt |
| Full `eee5738` hash-scope module, explicit git-archive copy | **64 passed in50.24s**; original assertions/probes, only child-origin guard added. Unrelated cases agree with final tree. | baseline-scopes.txt / baseline-binding.json |
| First focused check | 432 passed,3 failed,1 skipped; captured loader default bypassed existing monkeypatches. Fixed by None/default lookup at call time, then rechecked final bytes. | focused.txt |
| Final focused run: full hash-scope module, four DINO files, wp12 profiles, loopback without3 socket cases, six related diagnostic test groups | **437 passed,1 skipped in98.13s**; all65 hash-scope tests green; WinError1314 symlink privilege skip | final-focused.txt |
| Copied current baseline | **22 passed in17.79s**, import origin bound | copy-baseline.txt / copied-binding.json |
| Targeted copied mutations | **7/7 killed**, normal assertion/refusal failures; no collection error/crash/hang | mutation-results.json / M1..M7.txt |
| Ruff changed17 Python files | **All checks passed!** | ruff-final-clean.txt |
| ruff format --check same17 files | Exact output: **`17 files already formatted`** | format-final-clean.txt |
| Strict selected-file mypy, including all6 changed tests, follow-imports=silent | **Success: no issues found in 17 source files** | mypy-final-clean.txt |
| Regular-follow mypy all11 changed runtime files | **Success: no issues found in 11 source files** | mypy-runtime.txt |
| Source/config/scope preservation + diff check | All43/16 fields and3 methods preserved; scope definitions unchanged; profile files unchanged; diff check exit0 | final-source-manifest.json / audit.py |

| Mutant | Change | Tracked result |
|---|---|---|
| M1 (review RM1) | CUDA budget always RAM | eight activation rows:4 failed,4 passed; VRAM-only refusals lost |
| M2 (review RM2) | processor patch tokens=1 | eight activation rows:4 failed,4 passed; processor refusals lost |
| M3 | owned loader skips semantic validation | six refusal rows failed |
| M4 | re-add config top-level dino_identity import | all-scope invariant failed |
| M5 | re-add nested shared diagnostic dino_server import | all-scope invariant failed |
| M6 | DINO diagnostic uses generic loader | preflight sentinel failed before launcher |
| M7 | require guard accepts structural DTO | six refusal rows failed |

### not_run / residuals / stale scopes

- GPU smoke/evaluation of all eight variants, real weight loading/downloads/network/provider calls, CUDA numerical/memory/throughput qualification, live HTTPS/listeners and Linux runtime: prohibited/unavailable. Current evidence is Windows CPU, labelled random-model/contract tests and static checks.
- Three live socket tests deselected: `test_two_loopback_listeners_keep_dummy_keys_isolated_during_overlap`, `test_loopback_tls_verifies_ca_hostname_and_key_without_plaintext`, `test_loopback_tls_rejects_expired_leaf`. `test_run_root_symlink_is_refused` skipped for missing Windows privilege. No other required test skipped.
- Full suite/other unrelated tests, historical dtype-race/equivalence probes, N1 byte/hash probes, first/fix-round mutants and RM3: not_run, closed unchanged behavior or scope policy. RM1/RM2 replay was expressly requested and targets the moved validation. No new mutant left not_run.
- Prior G-F5 warm-pool/SPEC conflict, G-F6 N4 migration and G-F7 EV-01..03 evaluator remain recorded in the fix-round residuals; unchanged scope. Imported-test typing debt noted there remains outside this selected delta; runtime regular-follow check is green.
- Scope membership is restored; qualified manifests were neither widened nor re-hashed. Shared config/diagnostic source bytes changed, so previously hash-bound service/capacity reports remain stale until PM's normal source requalification. Passing closure tests does not certify live qualification. Old author/review receipts are historical; follow-up final source manifest binds this delta. No evidence record rebound.

Cleanup: removed20 owned scratch directories and154501520 file bytes; no links/junctions traversed. Only small reports/reproduction scripts remain in `.tmp/dino-followup/` (`cleanup-report.json`). All command sessions, test workers and diagnostic capture threads finished; no server or detached command was started. Existing prior-attempt scratch/cache was not treated as owned. Final diff check has no output; PM-owned files and profile/evidence membership remain unchanged.

### Exact follow-up files for PM (21)

- `src/image_correction/config.py`
- `src/image_correction/owned_service_diagnostics.py`
- `src/image_correction/dino_settings.py` (new)
- `src/image_correction/dino_diagnostics.py` (new)
- `src/image_correction/dino_artifacts.py`
- `src/image_correction/dino_backend.py`
- `src/image_correction/dino_capacity.py`
- `src/image_correction/dino_environment.py`
- `src/image_correction/dino_server.py`
- `src/image_correction/dino_service.py`
- `src/image_correction/dino_smoke.py`
- `tests/unit/test_dino_service.py`
- `tests/unit/test_dino_artifacts_backend.py`
- `tests/unit/test_dino_fix_round.py`
- `tests/unit/test_dino_followup.py` (new)
- `tests/unit/test_evidence_hash_scopes.py`
- `tests/unit/test_wp12_service_profiles.py`
- `docs/note/N065-dino-service.md`
- `docs/note/README.md`
- `implementation-notes.md`
- `tasks/R3_DINO_SERVICE_TASK.md`

### Follow-up handoff

- **Current status:** READY for PM acceptance of bounded CPU/source follow-up; no GPU/live-quality acceptance or commit.
- **What was already done:** F1/R1 isolated DINO settings/diagnostics; retained all validation/listener rules and profile values; full scopes agree with eee5738;437 focused passes;7 mutants killed; lint/format/typing green; audit and docs updated.
- **What the next agent must do:** PM inspects/stages the21-file delta and handles source requalification/integration; later separately authorized GPU/evaluator/client tasks retain their existing gates.
- **What must not be repeated:** closed C-F1/N1 probes, rejected Gemini APIs, unchanged historic mutants/full suite; qualified-manifest widening or DINO evidence rehash; GPU/real weights/network/Git writes without authorization.

# Agent brief footer (append verbatim to every brief; decision 183)

Rules that agents most often break. Breaking one fails the handoff.

1. **Environment:** project `.venv` only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `pytest -o pythonpath` set to your worktree `src` with forward slashes; assert the `image_correction` import origin first; pytest `-n` at most 2; basetemp, `TEMP` and `TMP` under `<worktree>/.tmp/<task>/`. No installs, GPU, model loading, downloads, provider or network calls unless the brief allows them.
2. **Never** open, list, search, copy or print `.secrets/`; never run Git commands that write `.git` (the PM stages and commits); never edit PM-owned files (`tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/DECISIONS_INDEX.md`).
3. **Do not assume.** Verify every library behaviour, default and file claim against installed source or a primary document and cite it; label anything unverified as an assumption. If the brief is ambiguous about product semantics, permissions or model identity, stop and report the question instead of guessing.
4. **Report truthfully:** quote the exact output of `ruff format --check`; list every test and mutant not run as `not_run` with a reason; never describe a test double as live evidence.
5. **Mutants and probes** run on a copied source tree under your scratch directory, never in place (another agent may be reading the worktree).
6. **Subprocess and multi-process tests** enable `faulthandler`; a worker crash, access violation or hang is a finding to diagnose and report, never ignored or retried away.
7. **Leave nothing running:** stop every server, worker, test runner and background command you started; no detached processes after your reply.
8. **Clean up** your own scratch before the handoff, keeping only small reports the handoff cites; never recurse through links or junctions.
9. **Configuration:** no hardcoded deployment or user choice; every new or changed setting is validated, in the relevant example or profile, and has an override and a refusal test; classify every retained literal.
10. **Test concurrency (decision 197):** run every pytest, mutant or probe test command through the machine-wide slot limiter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/pm-scripts/test_slot.py -- <absolute interpreter path> -m pytest ...` (absolute paths only). It allows at most 4 test commands at once (2 while a GPU job runs); never bypass it or run test commands in parallel outside it. Exception: a Codex sandbox cannot write the shared lock directory, so Codex agents run tests directly (one test command at a time, -n at most 2) and the PM enforces the limit by scheduling at most 4 test-running agents (2 during GPU jobs).

Latest explicit PM answer supersedes rule 10 for Codex here: direct tests, one command at a time, `-n` at most 2. The initial lock refusal remains recorded, not hidden.
