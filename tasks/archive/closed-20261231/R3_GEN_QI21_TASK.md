> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# GEN-QI21 attempt 1

2026-10-08?09; user-assigned GPT-6.1 Sol, high effort, service/protocol/evidence/lifecycle scope. Branch `r3-gen-qi21-20261008`, base `415b9b79e408b6ade0347358680f928246a0a296`. Implementation authorized by decisions 179/185/186/188a. No subagents or Git publication.

## Handoff

- **Current status:** CPU/source implementation complete; ready for the two independent high-risk reviews. Release/live qualification remains pending. The importer regression is not wholly green: inherited failures and worktree interpreter constraints are recorded below.
- **What was already done:** research gate, shared Generations route, pipeline client factory, explicit profiles/bounds/encoding, independent qualification binding, lifecycle/concurrency tests, 10 killed copied-tree mutants, operator smoke and documentation.
- **What the next agent must do:** review this delta; PM resolves inherited integration failures, installs the selected WeeLLM pin in phase 2, runs separately authorized GPU/each-runtime field-effect/cleanup/quality qualification and creates reviewed generation evidence. Keep generation disabled until then.
- **What must not be repeated:** no installs, provider calls, model/GPU loading, report relabelling, evidence hash rewriting or worktree full suite. CPU doubles and smoke delivery do not prove live inference, VRAM release, field effectiveness or quality.

## Configuration impact

The task template and this inventory were completed before runtime edits; the initial source blocker was resolved by the PM archive. Schema owners: `image_generation.py:111` (all defaults/bounds/managed encoding), `image_generation_client.py:33` (runtime/endpoint/security/identity/mapping/deadline/limits), `config.py` (optional listener/client blocks and active shared-model checks). Integration owners: `editor_service.py`, `editor_process.py`, `editor_worker.py`, `qwen21_editor.py`, `managed_service_server.py`, `external_openai_services.py`.

Profiles: `configs/dev.yaml` (both Qwen capacities), `configs/linux-h200.yaml` (external vLLM-Omni), `configs/qwen-image-2-1.example.yaml` (primary/aliased listener), `configs/external-sglang-qwen-image-2-1.example.yaml`. Generation is explicitly disabled. Unchanged shared configuration owns manifests, family/variant/task/format/quantization, device IDs/topology, RAM/VRAM, workers/batch/admission/queue/window, host-local GPU leases, request/startup/shutdown/kill deadlines, offline/cache/temp paths and unload-on-drain. No second heavy model or VLM is introduced.

## Research evidence

Paths under `.venv/Lib/site-packages` mean the canonical read-only environment. The PM snapshot is `.tmp/pm-input/weellm-f9330d1/`, archive of exact `f9330d1edf9c93424ba156b278245f153abd6cf7`; `PROVENANCE.txt:1` records origin/export. Raw inspection preceded implementation of the required gate.

| Question / API | Source and version | Read | Finding | Class |
|---|---|---|---|---|
| WeeLLM text-only entry | snapshot `weellm/pipelines/image/weetexttoimagepipeline.py:17-23,32-64` | raw | Text convenience entry calls its core without an image. It does not establish a separately qualified Qwen21 wrapper registration. | source-verified |
| Shared Qwen21 builder | snapshot `weeimagetoimagepipeline.py:24,50-74`; `weebasepipeline.py:289-425` | raw | Image wrapper requires an image and filters fields. Existing Edit loader returns the verified underlying unified pipeline; Generation uses that same core with `image=None`. | source-verified |
| Precision and selected device | snapshot `weebasepipeline.py:584-611`; installed Torch `cuda/__init__.py:231-274,704-722` | raw | Float32 is honored; BF16 can fall back. Active generation selects the configured CUDA device for construction/support checks and refuses unsupported BF16 before construction. No live precision claim. | source-verified / CPU double |
| Unified T2I parameters, template and negative CFG | Diffusers 0.41.0.dev0 `e0118ade2f60234c41bacf40330a7e2f61108849`, `pipelines/qwenimage21/pipeline_qwenimage21.py:211-217,244-247,505-533,669-679` | raw | Optional image, negative prompt, **true_cfg_scale**, geometry, steps, generators, n and KV cache; no `guidance_scale` substitution. CFG >1 and negative prompt must occur together. Count raw T2I template, no truncation. | source-verified |
| RoPE target block | same Diffusers `models/transformers/transformer_qwenimage21.py:677-709`; project `qwen_prompt_tokens.py:96-130` | raw | Target is the final block, at the current text frame; it has no following text that advances the frame. Generation guards retained T2I text frame below 8192. | source-verified |
| OpenAI request/response | OpenAI 3.13.0 `resources/images.py:983-1045`, `types/image_generate_params.py`, `types/images_response.py:51-64`, `types/image.py:13-23` | raw | JSON `/images/generations`, standard fields plus `extra_body`; created/data/b64 response. SDK compatibility is not runtime qualification. | source-verified |
| Async bounded HTTP interface | installed OpenAI `_base_client.py` imports `httpx2`; `httpx2/_transports/base.py:64-82`, `_content.py:27-35`, `_client.py:1904-1919` | raw | Async request/close contract; ByteStream supports both stream interfaces. Real SDK + mocked transport tests exercise this boundary. | source-verified / CPU contract |
| Credential/error boundary | `images_edit_qualification.py:1342-1609` | raw | Reuse credential spellings, header allowlist, strict UTF-8/JSON checks and read-only tracing refusal in an async boundary; bound all statuses before SDK logging/parsing. | source-verified / CPU contract |
| RGB / encoding | Diffusers `image_processor.py:128-148,778-786`; installed Pillow `PngImagePlugin.py:1328-1393`, `JpegImagePlugin.py:663-710`, `WebPImagePlugin.py:283-318` | raw | Explicit PNG compression, JPEG quality/subsampling and WebP quality/lossless/method; Initial RGB-only refusal was incorrect for pinned RGBA; fix round uses the existing explicit white alpha composite. Real Pillow synthetic-image tests. | source-verified / CPU experiment |
| Edit identity/evidence | N016/N033/N052; `editor_package_identity.py:57-138`, `openai_images_editor.py:1687-1750`, `images_edit_endpoint.py:132-155`, service/process/worker and qualification scopes | raw + notes | Exact provider/model/revision/runtime and artifact closure; qualified Edit reports never grant generation. Shared imported code changes stale the affected Edit scopes. | source-verified / project documentation |
| Current served runtime / provenance | `images_edit_served_evidence.py:640-702,901-929`; `flux2_editor.py:986-1021` | raw | Current distribution versions and pinned Git installs are rechecked and included in qualified server deployment; no model/device loading. CPU metadata doubles prove drift refusal. | source-verified / CPU contract |
| External field matrix | supplied N071, accessed 2026-10-08 | supplied note | Its unverified SGLang and cross-runtime claims remain unverified. No external pin/source/server was acquired here. External precision mapping is unverified and refused unless explicitly mapped and separately qualified. | documented; unverified items retained |

Mirror files: `editor_service.py` admission/scheduler/leases/unload/non-abandonable HTTP thread; `editor_process.py`, `editor_worker.py`, `editor_worker_protocol.py` ownership/framing; `qwen21_editor.py` pinned package/loader/token guard; `openai_images_editor.py`, `external_openai_services.py` SDK/security/factory; `images_edit_qualification.py` response boundary; `images_edit_served_evidence.py`, Qwen/FLUX/SDXL/Gemini manifests for scope binding.

## Design as built

- Authenticated JSON `POST /v1/images/generations`; dedicated authenticated `GET /v1/images/generations/capabilities`. Existing Edit service-info/projection, multipart fields, condition batches and provenance schema stay intact. Optional absent blocks preserve legacy dumps/routes.
- Explicit enhanced text wins; plain prompt is required and separately hash-bound. No rewrite/VLM call. Canonical ASCII geometry/multiple32, character/token/reserved-token guards, bounded steps/CFG/negative/seed/n/format/precision; malformed, duplicate and unsupported fields fail closed.
- One shared scheduler/admission/device-slot/lease pool. Compatible n=1 generation requests micro-batch; n>1 is one capacity-bounded native call, with consecutive seeds. Different operations never share one native batch. Separate selected workers can overlap Edit and Generation. Each transient batch unloads; cancellation/timeouts retain ownership/admission through cleanup.
- `AsyncImageGenerationClient.generate` and typed `create_async_openai_images_generation_client` factory use configured runtime mappings, one total deadline, no retries/redirects/ambient proxy/config fallback, bounded raw success/error responses, credential-reflection/tracing refusals, strict response/receipt/image binding and owned cancellation-shielded close (mirrors the Edit client). Quality remains `not_evaluated`.
- Qualification modes: disabled refuses; qualification serves operator probes without advertising fields; qualified requires a configured SHA-bound, strict unique-key GPU-live report matching identity, policy, full 179-module static/dynamic/subprocess import closure and deployment. Deployment comparison preserves JSON scalar types. Managed qualified deployment binds the entire listener plus current OS/Python/distribution/Git provenance through `images_edit_served_evidence.served_runtime_identity`; installed-pin drift refuses before advertisement and compute. Active managed generation accepts only the implemented GGUF bundle and refuses the unqualified safetensors identity without changing disabled Edit blocks; client deployment binds transport/mapping/limits. Report is an operator-managed qualification decision, not a hardware attestation; the smoke does not mint it.
- `scripts/qwen21_generation_smoke.py` is documented in N072: repeat configured runtimes, a few requests, exclusive artifacts, effective requests/hashes, client platform/library metadata and explicit unobserved server environment. Operator must attach actual server GPU/driver/runtime/artifact metadata. Script starts no service/model.

## Configuration audit

`G` below means both `editor.local.images_generations` / `editor.local_services.<id>.images_generations` and `generation.request`; profile columns `all` mean the four listed profiles (local blocks only where applicable). All G fields are required, including explicit nulls; all new client fields are required. Every row is `configurable`; stable constants are classified separately below. The shared listener/client policy and four managed identity labels are bound before dispatch; duplicate primary/service aliases of one endpoint are allowed.

| Value | Path | Validation / consumption | Profile | Override / refusal test |
|---|---|---|---|---|
| mode | G.mode | enum; qualified requires evidence, disabled inert | all | `test_configuration_overrides`; `test_evidence_identity_policy_source_deployment_and_class`; `test_profile_generation_is_explicit_disabled_and_no_edit_field_changes` |
| size | G.size | canonical ASCII WxH, side/multiple/pixel envelope | all | `test_enhanced_prompt_selected_and_bound`; `test_request_refusals`; `test_size_grammar_property` |
| num_inference_steps | G.num_inference_steps | strict integer within configured min/max; passed to core | all | `test_configuration_overrides`; `test_backend_generation_calls_real_adapter_text_only`; `test_request_refusals` |
| true_cfg_scale | G.true_cfg_scale | finite number within min/max; true CFG core argument | all | `test_configuration_overrides`; `test_request_refusals` |
| negative_prompt | G.negative_prompt | null or nonempty bounded text; required exactly when CFG >1; token guard | all | `test_configuration_overrides`; `test_request_refusals`; `test_backend_reserved_tokens_before_load` |
| seed | G.seed | strict integer >=0; seed+n-1 <= max_seed; per-image generators | all | `test_configuration_overrides`; `test_backend_generation_calls_real_adapter_text_only`; `test_seed_property` |
| n | G.n | strict integer 1..max_n; shared native batch capacity | all | `test_configuration_overrides`; `test_backend_generation_calls_real_adapter_text_only`; `test_request_refusals` |
| output_format | G.output_format | png/jpeg/webp and in declared subset; actual decoder format checked | all | `test_configuration_overrides`; `test_request_refusals`; `test_encoder_real_pillow_contract` |
| precision | G.precision | bfloat16/float32; request must match configured/shared loaded precision; selected-device support | all | `test_configuration_overrides`; `test_request_refusals`; `test_precision_guard_uses_configured_device` |
| min_side | G.min_side | 32..8192, multiple32 and <=max_side | all | `test_configuration_overrides`; `test_configuration_bounds_refused` |
| max_side | G.max_side | 32..8192, multiple32 and >=min_side; active shared envelope | all | `test_configuration_overrides`; `test_more_configuration_refusals` |
| max_pixels | G.max_pixels | 1024..67108864, >=min_side squared; active shared envelope | all | `test_configuration_overrides`; `test_configuration_bounds_refused` |
| min_steps | G.min_steps | strict 1..100, <=max_steps | all | `test_configuration_overrides`; `test_configuration_bounds_refused` |
| max_steps | G.max_steps | strict 1..100, >=min_steps | all | `test_configuration_overrides`; `test_more_configuration_refusals` |
| min_cfg | G.min_cfg | finite 1..30, <=max_cfg | all | `test_configuration_overrides`; `test_configuration_bounds_refused` |
| max_cfg | G.max_cfg | finite 1..30, >=min_cfg | all | `test_configuration_overrides`; `test_more_configuration_refusals` |
| max_seed | G.max_seed | 0..signed64 envelope; default/request n cannot overflow | all | `test_configuration_overrides`; `test_configuration_bounds_refused`; `test_request_refusals` |
| max_n | G.max_n | strict 1..8; active shared max_batch_size | all | `test_configuration_overrides`; `test_configuration_bounds_refused` |
| max_prompt_characters | G.max_prompt_characters | strict 1..65536, no hidden minimum validation text | all | `test_configuration_overrides`; `test_more_configuration_refusals`; `test_minimum_character_bound_is_usable_without_hidden_validation_prompt` |
| max_prompt_tokens | G.max_prompt_tokens | strict 1..8192; active shared tokenizer envelope and actual positive/negative count | all | `test_configuration_overrides`; `test_configuration_bounds_refused`; `test_backend_token_overflow_before_load` |
| output_formats | G.output_formats | unique nonempty supported tuple; default format belongs | all | `test_configuration_overrides`; `test_configuration_bounds_refused`; `test_more_configuration_refusals` |
| encoding | G.encoding | managed explicit object; external explicit null | all | `test_encoder_fields_required_and_override`; `test_client_nondefault_transport_overrides` |
| evidence_path | G.evidence_path | paired null/path, contained existing runs file, <=1MiB | all | `test_evidence_identity_policy_source_deployment_and_class`; `test_configuration_bounds_refused` |
| evidence_sha256 | G.evidence_sha256 | paired lowercase64, actual byte SHA checked | all | `test_evidence_identity_policy_source_deployment_and_class`; `test_qualification_json_duplicate_keys_and_deployment_types_refused` |
| png_compress_level | G.encoding.png_compress_level | strict integer 0..9; PNG compression, optimization disabled to preserve that declared level | managed profiles | `test_encoder_fields_required_and_override`; `test_encoder_refusals`; `test_encoder_real_pillow_contract` |
| jpeg_quality | G.encoding.jpeg_quality | strict integer 1..100; JPEG encoder | managed profiles | `test_encoder_fields_required_and_override`; `test_encoder_refusals`; `test_encoder_real_pillow_contract` |
| jpeg_subsampling | G.encoding.jpeg_subsampling | literal integer 0/1/2, bool refused; JPEG encoder | managed profiles | `test_encoder_fields_required_and_override`; `test_encoder_refusals`; `test_encoder_real_pillow_contract` |
| webp_quality | G.encoding.webp_quality | finite 0..100; WebP encoder | managed profiles | `test_encoder_fields_required_and_override`; `test_encoder_refusals`; `test_encoder_real_pillow_contract` |
| webp_lossless | G.encoding.webp_lossless | strict bool; WebP encoder | managed profiles | `test_encoder_fields_required_and_override`; `test_encoder_refusals`; `test_encoder_real_pillow_contract` |
| webp_method | G.encoding.webp_method | strict integer 0..6; WebP encoder | managed profiles | `test_encoder_fields_required_and_override`; `test_encoder_refusals`; `test_encoder_real_pillow_contract` |
| runtime | generation.runtime | three explicit runtime enums; managed encoding/mapping constraints | all | `test_client_nondefault_transport_overrides`; `test_client_configuration_refusals` |
| base_url | generation.base_url | http(s), exact v1 path, no credentials/query/fragment, valid port; managed endpoint binding | all | `test_client_nondefault_transport_overrides`; `test_client_configuration_refusals`; `test_managed_profile_listener_binding_and_policy_refusals` |
| allow_remote_endpoint | generation.allow_remote_endpoint | strict bool; non-loopback HTTPS/key required | all | `test_client_nondefault_transport_overrides`; `test_client_configuration_refusals` |
| service_api_key_file | generation.service_api_key_file | null or direct opaque project secret child; runtime-only validated loader | all | `test_client_nondefault_transport_overrides`; `test_client_configuration_refusals` |
| tls_ca_bundle_file | generation.tls_ca_bundle_file | explicit null or contained non-secret CA, TLS validation | all | `test_client_nondefault_transport_overrides`; `test_client_configuration_refusals` |
| extension_map | generation.extension_map | unique allowlisted field aliases; managed exact map, absent external fields precisely refuse | all | `test_client_nondefault_transport_overrides`; `test_client_configuration_refusals`; `test_external_unverified_field_mapping_refused` |
| request_timeout_seconds | generation.request_timeout_seconds | finite positive <=3600, total asyncio/transport deadline | all | `test_client_nondefault_transport_overrides`; `test_client_timeout_cancel_close_and_safe_error` |
| max_concurrent_requests | generation.max_concurrent_requests | strict 1..1024, immediate bounded admission | all | `test_client_nondefault_transport_overrides`; `test_client_requires_every_field` |
| max_response_bytes | generation.max_response_bytes | strict 1..268435456; all HTTP statuses bounded before SDK | all | `test_client_nondefault_transport_overrides`; `test_sdk_response_boundary_bounds_errors_and_closes_every_stream` |
| max_candidate_bytes | generation.max_candidate_bytes | strict 1..67108864; decoded candidate bound | all | `test_client_nondefault_transport_overrides`; `test_worker_envelope_binding_and_output_geometry` |
| model | generation.identity.model | exact four labels, validated identifier; active managed identity equals pinned shared bundle; report/receipt exact equality | all | `test_client_nondefault_transport_overrides`; `test_managed_profile_listener_binding_and_policy_refusals`; `test_evidence_identity_policy_source_deployment_and_class` |
| provider_id | generation.identity.provider_id | exact four labels, validated identifier; active managed identity equals pinned shared bundle; report/receipt exact equality | all | `test_client_nondefault_transport_overrides`; `test_managed_profile_listener_binding_and_policy_refusals`; `test_evidence_identity_policy_source_deployment_and_class` |
| model_revision | generation.identity.model_revision | exact four labels, validated identifier; active managed identity equals pinned shared bundle; report/receipt exact equality | all | `test_client_nondefault_transport_overrides`; `test_managed_profile_listener_binding_and_policy_refusals`; `test_evidence_identity_policy_source_deployment_and_class` |
| runtime_revision | generation.identity.runtime_revision | exact four labels, validated identifier; active managed identity equals pinned shared bundle; report/receipt exact equality | all | `test_client_nondefault_transport_overrides`; `test_managed_profile_listener_binding_and_policy_refusals`; `test_evidence_identity_policy_source_deployment_and_class` |

Every G field omission is tested by `test_every_setting_is_required`; every client omission by `test_client_requires_every_field`. Request default values and limits are exercised separately from profile parsing. Tests named above are in `tests/unit/test_image_generation.py`.

Unchanged/shared inventory: local artifact repository/revision/manifests/package format/quantization, CUDA IDs/count/worker strategy, RAM/VRAM/reserve/offload/KV cache/VAE tiling, queue/admission/batch/window, lease directory/deadlines, startup/request/shutdown/kill budgets and project-root cache/temp/offline/unload policy retain their existing validators and importer tests. Generations consumes the same registries/leases/process ownership. New cross-envelope refusals are active-mode checks, so disabled generation does not constrain qualified Edit overrides.

Retained literals: **configurable** = every field/profile value above and existing shared settings; **protocol-bound** = OpenAI JSON route/field/error/schema names, b64-only response, versioned internal generation envelope, required response fields, no retries/redirects, fixed refusal text, identifier/hash grammars and signed64 nonnegative seed envelope; **artifact-bound** = registered Qwen bundle/pins/classes, raw T2I/system template, geometry multiple32, RoPE8192, selected pipeline argument names, RGB/RGBA PIL output and explicit white alpha composite; **safety-bound** = parser/depth/body ceilings, strict unique-key/type checks, no NUL/reserved tokens/truncation, one native invocation per transient core, bounded admission/deadlines, late-work retention, authenticated remote HTTPS and read-only credential tracing refusal, PNG optimize=False preserving declared compression; **test-only** = doubles, synthetic images, temporary report GPU-live tags, dummy keys and golden pins; **defect** = no retained known defect in the changed production path. Float32 memory/quality/resource effects remain unqualified, not an implicit fallback.

## Pre-mortem: 18 tracked attack rows

The supplied count was corrected by PM from 19 to 18. Proposed catalogue test names were mapped to real tests. The catalogue?s separate generation weights/task, fixed n=1, mandatory request seed, required quality field and signed-receipt proposals are not approved semantics; decision 188a and the brief?s configured defaults/bounded n govern. No signature or quality acceptance is invented.

| Attack ID | Fail-closed invariant / tracked CPU test |
|---|---|
| ATK-MOD-01 | Shared approved unified bundle only; `test_editor_package_identity.py::test_a_gguf_identity_is_only_the_approved_bundle`, `test_qwen21_artifacts.py::test_runtime_bundle_rejects_unapproved_manifest_identity`; active managed four-label refusal test. |
| ATK-MOD-02 | Exact component closure; `test_qwen21_component_mapping.py::test_vae_closure_requires_exact_official_headers`, transformer/text-encoder rejection tests; existing `test_qwen21_editor.py::test_runtime_component_verification_fails_closed`. |
| ATK-MOD-03 | Registered quantization/key mapping only; `test_qwen21_component_mapping.py::test_unimplemented_quant_markers_fail`, package identity rejection tests. |
| ATK-PRO-01 | JSON only/no image or mask; `test_endpoint_contract_and_shared_generation_edit_admission`, `test_request_refusals`. |
| ATK-PRO-02 | Canonical/multiple32/bounded geometry; `test_request_refusals`, `test_size_grammar_property`. |
| ATK-PRO-03 | No common runtime mapping assumption; `test_external_unverified_field_mapping_refused`, `test_evidence_identity_policy_source_deployment_and_class`, `test_qualified_server_refuses_each_unqualified_requested_field`, `test_external_supported_request_fields_and_fixed_precision`; R1 killed in fix round. |
| ATK-PRO-04 | Explicit configured seed, bounded n and seed+n-1; `test_seed_property`, `test_request_refusals`, real-adapter text-only n/seed call test. |
| ATK-CFG-01 | Every field required/overridden/refused; required-field, configuration override/bounds, encoder tests and real-adapter arguments. Shared pinned scheduler remains inherited. |
| ATK-CFG-02 | Explicit bfloat16/float32 with selected-device support/no fallback; `test_precision_guard_uses_configured_device`, configuration/request refusal tests, active safetensors refusal and unchanged disabled Edit blocks. |
| ATK-RES-01 | Profile geometry/resource envelope before compute; `test_8gb_admission_rejects_2048_resolution`, configured geometry envelope refusal before compute. No new 8GB-fit claim. |
| ATK-RES-02 | Shared GPU lease; `test_generation_gpu_lease_conflict_releases_slot`. |
| ATK-RES-03 | Timeout/cancel retain ownership; `test_generation_timeout_keeps_admission_until_cleanup`, `test_generation_http_cancellation_drains_owned_runtime`, worker success/failure/unload and client cancel/close, including cancellation while close waits/drains. Real child lifecycle scenarios blocked by the worktree interpreter path are not claimed passed. |
| ATK-EVI-01 | Request/identity/format/geometry/output byte SHA receipt; `test_worker_envelope_binding_and_output_geometry`, `test_managed_client_rejects_each_mismatched_receipt` (qualified and qualification); R2 killed in fix round. Policy/qualification binds shared settings rather than a fictitious signature. |
| ATK-EVI-02 | Exact source/policy/deployment/identity, duplicate-key/type refusal; evidence loader tests, current-runtime-before-advertisement/compute and independent AST closure equality; existing Edit scope tests. |
| ATK-SEC-01 | Inherited listener key/TLS gate and validated remote client; endpoint authentication, client security refusals, managed inbound-key regressions in importer follow-up. |
| ATK-SEC-02 | No reflected body/header/exception above boundary; `test_logger_redacts_auth_header` (real SDK logger, mocked HTTP transport; trace refusal and reflected credentials), `test_worker_generation_failure_redacts_positive_and_negative_prompts`. |
| ATK-QLT-01 | Delivery != quality; `test_client_enhanced_round_trip_and_quality_separation`, operator smoke double checks; always `not_evaluated`. No VLM audit here. |
| ATK-QLT-02 | Guard actual raw T2I positive/negative template/reserved/token count; `test_backend_reserved_tokens_before_load`, `test_backend_token_overflow_before_load`. |

Sibling sweep: unknown/alias/multipart fields; Unicode/noncanonical geometry; bool/negative/overflow/NaN values; CFG/negative pair; all four identities and response/image hashes; evidence source/policy/deployment/types/duplicates; timeout/cancel/failure/lease/close; same-device queued operations versus two-worker overlap. CPU doubles at inference/transport boundaries, never live evidence.

## Checks and command evidence

Tested environment: Python 3.12.10; OpenAI 3.13.0; Pydantic 2.13.5; Hypothesis 6.168.3; Torch 2.14.0+cu130; Pillow 12.3.0. Canonical Python only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash worktree/copy `PYTHONPATH` and pytest override, asserted import origin, task-local TEMP/TMP/basetemps, faulthandler, <=2 pytest workers. PM explicitly waived the shared slot limiter after sandbox lock-directory refusal; subsequent test commands ran directly, serially, with PM scheduling.

| Check | Result |
|---|---|
| New generation suite | **165 passed** on the final implementation; earlier evidence/binding/closure/golden and close-cancellation subsets also passed. |
| Required direct importer selection | 147 files; **166 failed, 10899 passed, 71 skipped** initially. Do not treat as green. Exact selection: `.tmp/genqi21-a1/delta-files.txt`. |
| Failure follow-up, serial without CUDA remapping | **31 failed, 137 passed**; six scope omissions and one legacy factory keyword issue then fixed and verified. The other 24 failures are inherited/path/order cases below. |
| Scope/artifact/legacy factory verification | **56 passed, 1 skipped** (host denies symlink creation). |
| Hypothesis | 2 properties passed with `--hypothesis-profile=explore`; default ci profile also covered. |
| Baseline archive 415b9b7 | 7 failed/9 passed; additional 3 failed/3 passed; deliberate FakeRunner order reproducer 1 failed/1 passed. Baseline imports asserted. These are diagnosis, not feature acceptance. |
| Targeted mutants | **10/10 killed**, copied trees only; exact commands/summaries `.tmp/genqi21-a1/mutants.json`. |
| Ruff | `All checks passed!` |
| Ruff format --check | exact output: **`201 files already formatted`** |
| Mypy | `Success: no issues found in 199 source files` |
| Diff / instructions | `git diff --check` passed; AGENTS.md/CLAUDE.md remain byte-identical and unchanged. |

Full absolute commands and result summaries: `.tmp/genqi21-a1/checks.json`; importer/follow-up selections and residual node inventories are retained. Command recipes used the canonical interpreter with `-B -X faulthandler -m pytest`, worktree/copy absolute source override, task basetemp, no coverage/cache provider; lint/format/mypy ran through the same environment. No test commands overlapped.

Harness findings preserved: initial slot command did not run tests; two baseline selections named the wrong module and collected nothing; one ad hoc diagnostic omitted PYTHONPATH, imported canonical source and was discarded/repeated with origin assertion; initial CUDA_VISIBLE_DEVICES=-1 caused 49 startup-guard failures and was removed. One positive SDK fixture?s 1s deadline expired under cold parallel CPU setup; fixture budget became 5s, while timeout/refusal tests retain short deadlines. M6 initially did not execute because its basetemp parent was absent; M8 initial match found two unload sites. Only these harness targets were rerun after correction. Final self-review also closed duplicate report keys/scalar-type aliasing, cancellation of client close, current installed-runtime drift and unsupported managed package identity. No observed worker crash, access violation or hang was ignored/retried.

## Mutants

| ID | Changed invariant | Killing test |
|---|---|---|
| M1 | Allow unknown fields | request_refusals |
| M2 | Remove geometry multiple | request_refusals / size property |
| M3 | Select plain instead of enhanced | enhanced_prompt_selected_and_bound |
| M4 | Remove seed+n bound | request_refusals |
| M5 | Permit ineffective CFG/negative | request_refusals |
| M6 | Ignore implementation hash | evidence_identity_policy_source_deployment_and_class |
| M7 | Ignore request hash | worker_envelope_binding_and_output_geometry |
| M8 | Skip batch unload | runtime_failure_unloads_and_recovers |
| M9 | Ignore managed four-label identity | managed_profile_listener_binding_and_policy_refusals |
| M10 | Permit duplicate report keys | qualification_json_duplicate_keys_and_deployment_types_refused |

Initial M6 setup failure and M8 unmutated copy are not kills; corrected executions are the results above. Other mutants/probes are **not_run**, the targeted limit is 10; the later close/runtime/package guard additions have tracked regressions rather than extra mutants. Owned mutant/baseline/copied trees are removed at handoff.

## Residuals / not_run

- **Inherited integration failures:** correction candidate budget; two Qwen preauthorization fixtures; two dev FLUX-order/composition fixtures; B3 excessive-depth expectation. All reproduce on 415b9b7. No unrelated production fix in this attempt.
- **Inherited test order leak:** `test_editor_smoke.py::test_resource_non_return_rejects_success_report` leaves `FakeRunner.resources_returned=False`; following `test_editor_smoke_validation.py::test_child_resource_and_report_semantic_gates` fails. Baseline in that order reproduces; the latter passes alone. This is fixture isolation, not a GPU release result.
- **Worktree process constraints:** 17 follow-up cases require `<worktree>/.venv/Scripts/python.exe`; only canonical shared .venv is allowed. They fail before the intended worker scenario, as baseline probes/source confirm. Those real child crash/hang/timeout/reap scenarios are **not_run to completion** here; no link/install/workaround was introduced. Exact remaining nodes are in `residuals.json`.
- **Installed pin:** shared environment is WeeLLM `de0fa799329d24448fbdad65fcea57eaa6d653ba`, so the existing installed-pin test fails on base and head. Pinned text/image convenience wrappers are byte-identical to that older copy; `weebasepipeline.py` differs (pin SHA `4054a33195ea5520c15c2529a1676c7551cc37c1c8c874d806cc1f73dfad4ff4`, installed SHA `545745eca62f3df87a984554323a4974e679371b690b1ae862a3025be4c6ca53`); inspected dtype resolver matches. Streaming/lifecycle changes in the newer base are source-targeted, not installed/live tested.
- **not_run:** GPU smoke/inference/model loading/downloads; WeeLLM f9330d1 live precision/seed/n/negative/guidance/format/peak-memory/cleanup qualification; SGLang/vLLM endpoint and field-effect qualification; Linux/H200/8GB live resource/quality/performance; cloud/provider calls; whole-repository suite/CI (PM freeze/integration); fresh independent reviews (PM dispatch). No real server environment metadata was observed.
- **Qualification evidence producer:** the smoke writes artifacts and client metadata, not qualification authority. PM must review live sent-versus-effective fields, runtime/artifact/environment identity, overlap/cleanup and strict refusal results before configuring a qualified report. Empty external maps/unknown precision remain unsupported.

## Stale evidence scopes

No stored report/hash was rewritten. Changed shared files plus new imports stale Qwen base/service/private-HTTP; SDXL and FLUX service scopes; FLUX private-HTTP; served/capacity-one scopes; Gemini reference scope. Exact owners: `qwen21_qualification` BASE/SERVICE/HTTP, `editor_concurrency_smoke` SERVICE, `flux2_service_concurrency_smoke` SERVICE, `flux2_private_http` IMPLEMENTATION, `images_edit_served_evidence` MICRO_BATCH/CAPACITY_ONE, `gemini_reference_smoke` IMPLEMENTATION. The manifests include new generation modules; affected full top scopes also gain `images_edit_qualification.py` and `owned_service_diagnostics.py` via the reused credential boundary. Independent closure tests pass. SDXL/FLUX two-file base scopes are unchanged, while consumers binding changed service/top scopes are stale.

Dev/Linux runtime configuration pins deliberately changed to `0a74267589691bb19e330b893fa8818afec6b00c1b06d01ef415767c251618b4` / `178bdb280cce81c885d6278b18f859dbc774e3b4cf9e54faa5c97e53ffd7a12b`; baseline 415b9b7 reproduces prior pins. Other golden profile/gate pins are unchanged.

## Exact file list

- `README.md`
- `configs/README.md`
- `configs/dev.yaml`
- `configs/external-sglang-qwen-image-2-1.example.yaml`
- `configs/linux-h200.yaml`
- `configs/qwen-image-2-1.example.yaml`
- `docs/editors.md`
- `docs/note/N072-qwen21-images-generations.md`
- `docs/note/README.md`
- `implementation-notes.md`
- `scripts/qwen21_generation_smoke.py`
- `src/image_correction/config.py`
- `src/image_correction/editor_concurrency_smoke.py`
- `src/image_correction/editor_process.py`
- `src/image_correction/editor_service.py`
- `src/image_correction/editor_worker.py`
- `src/image_correction/external_openai_services.py`
- `src/image_correction/flux2_private_http.py`
- `src/image_correction/flux2_service_concurrency_smoke.py`
- `src/image_correction/gemini_reference_smoke.py`
- `src/image_correction/image_generation.py`
- `src/image_correction/image_generation_client.py`
- `src/image_correction/images_edit_served_evidence.py`
- `src/image_correction/managed_service_server.py`
- `src/image_correction/qwen21_editor.py`
- `src/image_correction/qwen21_qualification.py`
- `tasks/LESSONS_LEARNED.md`
- `tasks/R3_GEN_QI21_TASK.md`
- `tests/unit/test_auto_reference_off_golden.py`
- `tests/unit/test_image_generation.py`

## Cleanup

Owned scratch cleanup removed 601,162,799 bytes in 33,091 files (0 links removed without traversal). Baseline/mutant/copied trees, basetemps, caches and helper scripts are gone. Only 138,579 bytes of compact reports/selections/manifests remain, plus `cleanup.json`; process scan found no owned runner/test processes. See `.tmp/genqi21-a1/cleanup.json`. No Git staging/commit/push, PM-owned task file edit, credential inspection, install or provider call.


## Attempt 1 ? fix round 1

**Current status at fix-round start:** IMPLEMENTING; both committed first reviews read fully.
**What was already done:** PM merged C-F1-F6, G-1-G-4 and P3 notes; original CPU evidence remains historical.
**What the next agent must do:** review the complete fix delta and qualify GPU/external runtimes later.
**What must not be repeated:** importer-wide/full suite, known 15 worktree launcher failures, GPU/network/install or Git writes.

### Configuration impact (before runtime edits)

Generation policy is excluded from the Edit base digest; generation listener binding excludes Edit evidence references. No inference default changes. Qualified source/runtime/deployment snapshots are constructed once; only evidence bytes are checked per request off the loop. Disabled policy no longer relaxes Edit precision. The client gains explicit `generation.server_fixed_fields` (canonical extension names, expected values bound by request policy and qualification); all four generation profiles show it. Managed requires all implemented request fields and no fixed fields; external mappings and fixed fields are disjoint, with unmapped requested values refused. Existing client concurrency/candidate limits gain effect tests. Smoke seeds advance by configured n, package metadata includes httpx2, all execution exceptions mark failure without prompt diagnostics. Schema ceilings remain bounded parser safety limits; no deployment choices are introduced.

### Fix research evidence

| Question | Primary source | Finding / class |
|---|---|---|
| Actual decoded channels/mode | Installed Diffusers e0118ade, `models/autoencoders/autoencoder_kl_qwenimage21.py:1137,1173`; `pipelines/qwenimage21/pipeline_qwenimage21.py:842`; `image_processor.py:128-149`; existing `qwen21_editor.py:1018-1033` | VAE default out_channels=4, unchanged PIL conversion preserves RGBA; use existing explicit white alpha composite. Source-verified, no live inference. |
| SDK exception envelope | Installed OpenAI 3.13.0 `_client.py:1617`, `_exceptions.py:69-76` | SDK unwraps `error` before populating body/code; support both documented nested envelope and SDK-unwrapped dict. Review's claim that actual SDK always keeps nested body is not true for installed source. Source-verified. |
| External field support | Supplied N071 endpoint matrix | vLLM documents steps/true CFG/negative/seed; precision request support unverified; SGLang exact schema unverified. Fixed fields are explicit qualification-bound declarations, never evidence of live support. Documented/unverified. |


### Fix design and bug-class sibling sweep

| Triage | Result and tracked regression | Sibling sweep |
|---|---|---|
| C-F1 | `_base_config_sha256` excludes the complete generation-only field; no envelope/API rewrite was needed. `generation_listener_digest` uses an explicit shared loader/resource/listener inventory and excludes Edit policy/evidence. `test_edit_base_digest_independent_of_all_generation_states`; `test_generation_listener_digest_and_consistent_evidence_pair` accepts a synthetic generation report through the real loader and proves both digests remain consistent. | Absent, disabled, qualification, qualified two SHA/path pairs; both Edit evidence path/hash pairs; Edit inference/reference/endpoint fields; a changed shared endpoint still invalidates generation. CPU binding proof, never GPU qualification. |
| G-1 | Nested OpenAI and SDK-unwrapped errors preserve only allowlisted code/param/status. Edit mapper swept and hardened too. `test_error_envelope_shapes_preserve_precise_refusal`; `test_edit_error_mapper_sweeps_openai_error_shapes`. | 400/429/503; nested/unwrapped/attribute/invalid code. Installed SDK already unwraps actual HTTP errors; nested doubles demonstrate the added envelope compatibility. |
| G-2 | Explicit existing RGBA-over-white rule before managed encoding; unexpected modes use `output_mode_unsupported` in worker/server/client finite vocabulary. `test_pinned_vae_rgb_and_rgba_have_explicit_white_flatten`; `test_unsupported_vae_modes_have_precise_refusal`. | RGB/RGBA across PNG/JPEG/WebP; alpha zero yields white; L/CMYK refuse. No live VAE decoding. |
| C-F2 | Source digest, served runtime and deployment validated once at app/client construction. Per-handoff/capability evidence reads are bounded to 1 MiB + 1 and re-resolve containment/hash off loop, retaining the cached validated report. `test_qualified_requests_keep_heartbeat_and_cache_loaded_source_identity`. | Server and client: two concurrent requests, 120 ms labelled source/runtime/file-read delays, 5 ms heartbeat with <80 ms maximum gap, zero repeated source/runtime calls; changed file bytes still refuse. Cached runtime represents loaded instance; a newly constructed app still refuses pin drift. |
| C-F3 | New killing coverage: `test_qualified_server_refuses_each_unqualified_requested_field`; `test_managed_client_rejects_each_mismatched_receipt`. ATK-PRO-03 and ATK-EVI-01 rows corrected above. | Four omitted requested fields; receipt request SHA, identity, size and image SHA in qualified/qualification modes. R1/R2 are now killed. Parent frame guard R3 remains redundant with service validation, not claimed as a new killing test. |
| G-3 | Explicit per-profile mapped versus server-fixed fields. Fixed values are exact configured policy values bound by qualification; changed/active unmapped values refuse before HTTP. `test_external_supported_request_fields_and_fixed_precision`; fixed-value and configuration refusal tests. | Both external runtime labels, qualification/qualified, partial maps and absent precision control; steps/CFG/seed/negative overrides; null negative omitted only when not explicitly requested. No automatic cross-runtime aliases, inferred server defaults or support advertisement. SGLang mappings and external precision remain unverified until operator qualification. |
| G-4 | Named ATK-RES-01 `test_8gb_admission_rejects_2048_resolution`; ATK-SEC-02 `test_logger_redacts_auth_header`. | Oversize configured dev envelope refuses before backend admission; real SDK debug logger on mocked HTTP and trace-preflight refusal expose no dummy credential. No claim of physical 8 GB fit or a logger-rewriting filter. |
| C-F4 / C-F6 | Disabled generation cannot relax either profile or backend Edit precision; concurrency/candidate overrides have observed effects. | `test_disabled_generation_cannot_relax_edit_precision`; `test_client_concurrency_override_changes_admission` (limits 1/3, 429); `test_client_candidate_limit_override_changes_decoding` (byte boundary, zero refusal). |
| C-F5 / Gemini P3 | Smoke steps seeds by n, records httpx2 safely and writes fixed failure markers for execution exceptions. Incompatible local managed client/listener refuses. | `test_smoke_distinct_seed_groups_httpx2_and_arbitrary_failure_marker`, count ceiling/package-absence tests; `test_managed_client_refuses_incompatible_local_listener`. Pre-output path/origin failures cannot create a marker at an invalid destination and still raise visibly. |
| Opus notes | Prompt/negative text redacted by existing bounded diagnostic formatter; Edit diagnostic launch flag on generation refuses. Double cancellation counter leak reproduced and fixed by await-free release plus idle Event for close. | `test_worker_generation_failure_redacts_positive_and_negative_prompts` (normal/diagnostic); `test_double_cancel_cannot_leak_active_count_while_condition_is_held`. No child/model started. |

### Fix-round Configuration audit

All retained rows in the original audit still apply; the following rows amend/add the affected behavior. No inference default was changed.

| Value/behavior | Validated path | Validation/effect | Profile/example | Override/refusal test | Literal class |
|---|---|---|---|---|---|
| Server-fixed extension names and exact values | `generation.server_fixed_fields`, `generation.request.{precision,seed,num_inference_steps,true_cfg_scale,negative_prompt}` | Required unique canonical tuple; disjoint map; managed tuple empty; changed fixed values refuse; policy + deployment evidence bind exact expected values | dev/Qwen `[]`; Linux/SGLang `[precision]` pending qualification | external supported/fixed tests, all fixed-value overrides, `test_fixed_field_configuration_refusals`, `test_client_requires_every_field` | configurable values; protocol-bound field names |
| Actual runtime request mapping | `generation.extension_map` | Only actively carried fields require map and qualified support; explicit null requested field still requires support; no dropped non-null setting | all four profiles | external supported request/fixed precision and unmapped-negative tests | configurable |
| Edit precision when generation disabled | `editor.*.dtype`, `images_generations.mode` | Disabled equals absent for Edit precision validation; active float32 remains separately evidence bound | dev/Qwen | disabled precision + existing configured-device test | configurable |
| Client simultaneous admission | `generation.max_concurrent_requests` | Observed active limit; synchronous counter cleanup cannot be interrupted; close waits idle | all profiles | limit 1/3 effect; zero refusal; double-cancel regression | configurable; safety-bound cancellation invariant |
| Client candidate bound | `generation.max_candidate_bytes` | Decoded-byte boundary changes acceptance | all profiles | exact size / one byte below / zero refusal | configurable |
| Independent evidence scopes | generation evidence path/SHA, existing Edit evidence path/SHA | Generation policy excluded from Edit config; shared listener inventory excludes all Edit references/policy; source/runtime checked at construction, evidence bytes per handoff off loop | all profiles retain disabled mode | digest five-state/pair, heartbeat/file replacement, stale-source tests; M1-M6 | configurable references; protocol-bound digest inventories; safety-bound byte ceiling |
| Smoke count and seed groups | CLI `--count`, configured request seed/n/max_seed | Required count 1..8; sample starts seed + sample*n; ordinary seed bounds still apply; failed execution marks report | operator CLI examples in N072 | count 3/n2 observes seeds 5,7,9; count 0/9 refuses; arbitrary exception marker | configurable count; safety-bound probe ceiling; test-only fixture seeds |
| Decoded alpha rule | pinned Qwen VAE output / existing `flatten_rgba_over_white` | RGB unchanged; RGBA explicit white composite; other modes precise refusal | encoding block unchanged | RGB/RGBA each format + L/CMYK refusals | artifact-bound pinned decoder/convention; protocol-bound refusal code |

Additional retained-literal classification (C-F6): `loopback-generation-placeholder` is protocol-bound anonymous-loopback SDK header material, never a remote credential; SDK `3.13.0` is artifact-bound to the inspected SDK/fork; absolute schema ceilings (steps 100, CFG 30, n 8, side 8192, pixels 2^26, timeout 3600, concurrency 1024) are safety-bound project parser/resource ceilings above configurable per-deployment bounds, not GPU fit or quality evidence. Smoke count ceiling 8 is safety-bound bounded operator-probe cost. Fixed names, schema/error strings and shared digest inventory names are protocol-bound; 1 MiB report/read ceiling and cancellation-free release are safety-bound. All fixture times, colors, hashes, dummy keys, report tags and heartbeat 80 ms are test-only. No new hidden deployment default.

### Fix-round checks

Environment/import origins were asserted in the worktree, baseline copy and each mutant copy. Canonical project venv only; user site/bytecode disabled; faulthandler enabled; TEMP/TMP/basetemps in `.tmp/genqi21-f1`; ANTHROPIC_BASE_URL removed by name. Test commands ran directly, one at a time, -n 2, under PM's Codex exception. No installs/model loads/GPU/network/provider calls. Exact argv ledger: [commands.json](../.tmp/genqi21-f1/commands.json); mutant argv: [mutants.json](../.tmp/genqi21-f1/mutants.json).

| Check | Result |
|---|---|
| New regressions on pre-fix code | 10 failed / 6 passed (expected reproductions) |
| Additional regressions on copied HEAD 6729dc1 | 7 failed / 2 passed (expected reproductions) |
| Focused eleven modules including every touched test | **522 passed, 4 skipped**, 121.87 s |
| Hypothesis `explore` request-validation properties | 2 passed |
| Final report-pair/source guard delta | 2 passed |
| Final smoke count/package delta | 3 passed |
| Targeted copied-source mutants | **10/10 killed**, no crashes/hangs; original R1 and R2 killed |
| Ruff / format on changed 13 Python files | `All checks passed!`; exact format output: **`13 files already formatted`** |
| Mypy changed production 10 files; final evidence-helper delta | `Success: no issues found in 10 source files`; `Success: no issues found in 1 source file` |
| Read-only Git diff whitespace check | passed |

Initial focused follow-up had 219 passes and one obsolete disabled-float32 expectation; updated to require refusal and covered by the final 522-pass run. No failure was retried away. Four skips are the existing Qwen tokenizer tests at lines 973/1009/1062/1080: pinned local processor files absent. Detailed small reports: [checks.json](../.tmp/genqi21-f1/checks.json).

| Mutant | Guard removed/reverted | Result / focused selector |
|---|---|---|
| M1 | Edit generation-policy exclusion | killed / five-state digest |
| M2 | Listener independence from Edit evidence | killed / consistent pair and listener sweep |
| M3 | Startup implementation SHA binding | killed / evidence identity-policy-source-deployment |
| M4 | Per-request evidence file SHA | killed / server and client heartbeat/file replacement |
| M5-R1 | Qualified server requested-field allowlist | killed / four omitted fields |
| M6-R2 | Managed client receipt binding | killed / eight mismatched receipts |
| M7 | Nested OpenAI error unwrapping | killed / three nested error statuses |
| M8 | Explicit RGBA flatten | killed / three RGBA output formats |
| M9 | Changed server-fixed value refusal | killed / seed/steps/CFG overrides |
| M10 | Cancellation-free admission release | killed / double cancel under held condition |

### Fix-round not_run / residuals / stale scopes

- **not_run:** 15 known `test_editor_process.py` child-process failures (explicit PM exclusion; worktree has no venv launcher); real generation child reap/GPU/model load; external runtimes, provider/network; full suite and importer-wide rerun (explicit scope); original author/reviewer mutant replays including equivalent R3 (superseded by this delta's 10 targeted mutants); Linux/Windows CI and live performance/quality; mypy tests (project production-source scope; test correctness covered by Ruff/pytest). Original 24 importer residuals and installed WeeLLM de0fa799 versus target f9330d1 remain as recorded above, not erased by this round.
- **C-F7:** PM owns integration wording/comment cleanup; not repeated here. N072/index/config docs changed only for actual RGBA, fixed fields and cached evidence behavior.
- Existing 8-key operator qualification attestation binds policy/source/identity/deployment; it still is not independently linked to smoke artifacts. Operator must retain/inspect sent-versus-effective, server environment and GPU evidence before marking qualified. No claim that CPU doubles qualify runtime support, quality, VRAM release, reproducibility or performance.
- Changed source stales generation's transitive implementation scope and the existing Qwen BASE/SERVICE/HTTP, editor concurrency SERVICE, FLUX service SERVICE/private HTTP IMPLEMENTATION, served MICRO_BATCH/CAPACITY_ONE and Gemini reference IMPLEMENTATION scopes. Shared Edit config proof no longer depends on generation mode/hash, but source changes still require the existing qualification process once. No stored evidence report/hash was rewritten.
- Profile hash comparison against copied HEAD 6729dc1 reproduces old dev/Linux pins `0a742675...` / `178bdb28...`; explicit fixed-field declarations produce new pins `f1639a94f62a65b00efd22e7c72b59b06af0f4dd691037d469cded87fb2eee8e` / `57f410a4cce9afea987e346db70ea063376d40d9ddb4c3122db1e1190d576627`. Other golden/gate pins unchanged. Full values: [baseline-profile-hashes.json](../.tmp/genqi21-f1/baseline-profile-hashes.json), [profile-hashes.json](../.tmp/genqi21-f1/profile-hashes.json).

### Exact fix-round file list (for PM)

- `configs/README.md`
- `configs/dev.yaml`
- `configs/external-sglang-qwen-image-2-1.example.yaml`
- `configs/linux-h200.yaml`
- `configs/qwen-image-2-1.example.yaml`
- `docs/note/N072-qwen21-images-generations.md`
- `docs/note/README.md`
- `scripts/qwen21_generation_smoke.py`
- `src/image_correction/config.py`
- `src/image_correction/editor_service.py`
- `src/image_correction/editor_worker.py`
- `src/image_correction/image_generation.py`
- `src/image_correction/image_generation_client.py`
- `src/image_correction/managed_service_server.py`
- `src/image_correction/openai_images_editor.py`
- `src/image_correction/qwen21_editor.py`
- `src/image_correction/qwen21_qualification.py`
- `tasks/LESSONS_LEARNED.md`
- `tasks/R3_GEN_QI21_TASK.md`
- `tests/unit/test_auto_reference_off_golden.py`
- `tests/unit/test_image_generation.py`
- `tests/unit/test_image_generation_fix_round.py`

### Fix-round handoff

- **Current status:** READY for fresh review of the CPU/source fix delta; live qualification remains not_run.
- **What was already done:** every merged class addressed, sibling regressions, configuration audit, focused checks, 10 killed mutants, source/runtime provenance residual retained; no commit or Git writes.
- **What the next agent must do:** fresh delta review; PM integration wording and source-scope requalification; approved phase-2 f9330d1 install and real GPU/external smoke with effective fields/environment/artifacts.
- **What must not be repeated:** full/importer-wide suite, excluded child-process failures, equivalent R3, original mutant replay, installs/GPU/network in CPU review, PM-owned-file edits or Git writes.

Final worker-origin assertion delta: 2 passed; both xdist workers collect the two generation modules and assert source origin. Ruff rechecked those changed test bytes; final exact format output remains `13 files already formatted`. Report cleanup first stopped on UTF-16 decode before deleting anything; corrected by BOM inspection, recorded in LESSONS_LEARNED. Removed 214,558,174 bytes / 1,539 files (copied source trees, basetemps, owned caches and harnesses), retained only small reports and verified frozen source hashes. [cleanup.json](../.tmp/genqi21-f1/cleanup.json). The pre-existing reviewer Hypothesis cache was not deleted because ownership cannot be separated. All owned command handles completed; no server/model process was started. Full-machine CIM census was `not_run` (sandbox access denied), recorded in [process-check.json](../.tmp/genqi21-f1/process-check.json); no permission workaround.


### C-F2 final self-review: deadline and cached configuration ownership

Two further siblings were reproduced before fixing: slow evidence I/O happened outside the client timeout (1 failed, 9.95 s); bounded synchronous decoding could return success after expiry (1 failed, 4.00 s). One absolute deadline now covers evidence read, transport, validation and metadata hashing; expiry produces `deadline_exceeded` / 504. A configuration/returned-metadata mutation also bypassed the cached binding (1 failed, 9.59 s). The client now owns a deep private construction snapshot, keeps its report private, exposes detached settings, and copies returned identity metadata. New configuration requires a new client/qualification, preserving configured transport authority.

Primary source: installed Pydantic **2.13.5**, `main.py:393-425,990-1009` (`model_copy(deep=True)` calls `__deepcopy__`, deep-copies model dictionaries/extra/private state); `version.py:11` pins the inspected version. Copies do not revalidate data; construction uses the already validated model with no update. CPU mutation regression confirms ownership, not live qualification.

| Configuration audit amendment | Validation / profile | Override/refusal test | Literal class |
|---|---|---|---|
| `generation.request_timeout_seconds` | Existing positive bounded timeout in all four profiles; same absolute deadline through evidence/response processing | `test_qualified_evidence_read_uses_client_total_deadline`; `test_client_deadline_checked_after_bounded_output_validation`; prior transport timeout/concurrency/cancel tests | configurable timeout; protocol-bound 504; test-only 20/80/120 ms delays |
| Cached identity/extension/deployment settings | Validated construction model deep-copied; detached public settings and result identity; report remains private | `test_cached_client_binding_owns_configuration_and_metadata_copies` mutates input, public view and result, then observes original model/seed mapping on the next request | configurable values; safety-bound snapshot ownership |

Checks after these source changes: deadline/cancel/heartbeat/admission subset **7 passed**; generation modules **230 passed**, then final owned-snapshot delta **231 passed**. Final Ruff on all changed Python files: `All checks passed!`; exact format output `13 files already formatted`. Mypy final client delta: `Success: no issues found in 1 source file`. Only M6-R2 and M9 are replayed because their `_settings` binding lines changed; the other eight target lines are unchanged, so replay is not_run (no new information). Their final results are in [mutants-final.json](../.tmp/genqi21-f1/mutants-final.json). Total remains 10 unique targeted mutants; two justified replays.

Final seal: after moving the expiry check after metadata hashing, the three deadline/configuration ownership regressions passed (15.72 s); Ruff on the two changed files passed (`2 files already formatted`), and final client mypy passed. The prior complete changed-file format check output is exactly `13 files already formatted`; the other eleven files did not change. M6-R2 and M9 final replays killed (8 and 3 failed respectively); no other unchanged mutant replayed. All source/cache snapshot changes are covered by the final 231-pass generation run plus this three-test seal.

Final cleanup total: 412,118,086 bytes / 2,357 files, including final mutant copy and deadline test/cache trees. Only small report files remain under `.tmp/genqi21-f1`; all owned command handles completed and the final source manifest matches. Git HEAD remains 6729dc1 on r3-gen-qi21-20261008; 22 fix-round files listed above, no commit.

## N1-N4 follow-up (2026-10-09)

### Task brief and Configuration impact

- Objective: isolate every Edit listener evidence projection from generation-only policy; share the generation error vocabulary, preserve the parent output-mode refusal, cover every generation listener digest field. CPU/source scope only.
- Configuration impact: no new operational settings, defaults or profile changes. Existing `editor.local_services.*.images_generations` must not affect Edit HTTP/served evidence or Edit route identity. Shared model/artifact/topology/resource settings remain bound. Error codes and statuses are protocol-bound; fixture values are test-only. Schemas/profiles remain unchanged (`config.py`, dev/linux-h200 and Qwen examples).
- Constraints: canonical read-only venv, serial direct CPU tests (PM slot exception), no real child startup, GPU, network, model load, installs or Git writes.

### Research evidence

| Question | Source / version | Read | Finding | Class |
|---|---|---|---|---|
| Remaining Edit binding consumers/producers | `qwen21_qualification.py:2310-2337`, `images_edit_served_evidence.py:785-791`, `images_edit_qualification.py:3785`, sibling `flux2_private_http.py:650`, `wp8_live_process.py:748`; fix1 review | raw | Whole listener dumps bind generation state; base/service digests already isolate it. Replace only generation-policy projection, retaining every Edit/shared field. | source-verified |
| Error boundary | `editor_service.py:1598-1646,1667-1699`, `image_generation_client.py:394,445-475,523`, `qwen21_editor.py:132-141`, `editor_process.py:806-829` | raw | Precise server statuses survive SDK mapping only for allowlisted codes; parent drops output mode. Reuse existing SDK evidence in fix-round section; no new external API. | source-verified |
| Listener field inventory | `managed_service_server.py:513-599` | raw | Explicit inventory includes transformer GGUF and all shared loader/resource fields; excluded child fields are Edit evidence/inference only. Independent parameterized test inventory must kill omission. | source-verified |

### Design and sibling sweep as built

- N1: `LocalEditorSettings.edit_evidence_projection()` excludes only `images_generations`. Qwen and FLUX HTTP evidence producers, served Images Edit producer/consumer and correction route facts use it. Legacy recorded full snapshots are projected before comparison. Every other listener field remains bound; changing Edit steps still refuses. Base/service/wire digests were swept: their explicit backend/capacity/transport projections already isolate generation policy. Profile digests remain provenance, as documented by the served-evidence contract. N072's disabled-block claim is now true for these scopes without a wording change.
- N2: `image_generation.SERVER_ERROR_CODES` is the single server/client vocabulary. Both client error mappers retain the HTTP status, including multiple legitimate statuses for one code; the server maps an unknown internal code to payload-free `runtime_failed` 500. The independent frozen status oracle covers every catalogued code, literal GenerationError producer, parent geometry refusal and six finite stages. The real installed SDK is exercised through an in-memory `httpx2.MockTransport`, never a provider call.
- N3: parent framing preserves `output_mode_unsupported`; service mapping preserves the adapter's 502. The framing regression uses BytesIO and the actual IPC thread/decoder with a labelled process double, joins it, and never launches a child.
- N4: independent test inventory binds 65 top-level listener fields and 23 Qwen/service fields, including every artifact field, dtype, topology, limits and lifecycle field. DTO changes deliberately isolate digest coverage from configuration validators; these are test-only values, not qualified configurations.

### Configuration audit

| Changed behavior/value | Configuration path | Validation | Profile/example | Override/refusal test | Literal class |
|---|---|---|---|---|---|
| Generation state excluded from Edit evidence | `editor.local_services.*.images_generations` (mode, evidence path/SHA, all policy fields) | Existing GenerationSettings unchanged; projection omits only this block | Existing dev/linux-h200/Qwen examples unchanged | `test_edit_http_digest_generation_invariance`, all 25 served-state pairs; Edit-step change refuses; exact remaining-field projection assertion | protocol-bound field name; configurable values unchanged |
| Shared listener inventory remains bound | Existing LocalEditorSettings, qwen_image, service | Existing validators unchanged; hash tests use explicitly unvalidated copied DTOs to isolate each field | Existing profiles unchanged | `test_every_generation_listener_field_bound`, `test_generation_listener_child_field_bound`; all declared inventory fields | protocol-bound inventory; test-only overrides |
| Error vocabulary and exact status | Generation server/client protocol (no deployment setting) | Shared allowlist; unknown code maps to runtime_failed 500; HTTP status stays in 400-599 | No profile field: wire contract | `test_server_vocabulary_single_source_and_complete`, every 52 code / 54 code-status pair, `test_generation_server_refuses_unknown_error_vocabulary` | protocol-bound codes/statuses; test-only response bodies |
| Parent output mode error | Existing worker protocol | Framed generation identity/envelope and fixed code allowlist; explicit service 502 | No setting: unsupported decoded mode refusal | `test_parent_preserves_output_mode_error_frame`, `test_generation_service_worker_status` | protocol-bound code/status; test-only stream/process |

### Checks

Exact commands, interpreter flags, forward-slash source selection and exit codes: `.tmp/genqi21-n14/commands.jsonl` and `mutants.json`. TEMP/TMP/basetemp/caches are task-local; ambient ANTHROPIC_BASE_URL was removed by name. Import origin asserted in parent, test modules/xdist workers and copied tree. No slot-limiter workaround; tests ran serially under the PM exception.

| Check | Actual result | Class/report |
|---|---|---|
| Pre-fix regressions | Qwen HTTP has 5 distinct digests; served state changes refuse; projection/producer tests fail; corrected parent framing fails at the precise error-code guard | CPU; `before-corrected.txt`, `before-parent.txt`. Initial fixture mistakes (route lookup, stream consumption, zero frame generation) were corrected and are not defect evidence. N2's valid pre-fix counterfactual is N2-vocabulary below. |
| 14 affected modules, including shared Edit producers/consumers, worker, evidence scopes and golden profiles | **914 passed, 7 skipped, 1 failed**, 256.23 s | CPU / labelled doubles; `regression.txt`. Failure is untouched Windows real-child ownership test requiring absent worktree `.venv`; it failed before spawn, no retry/workaround. |
| Final copied-source follow-up baseline | **161 passed**, 14.99 s; copied src/test bytes verified identical to final worktree | CPU / labelled doubles; `mutant-baseline.txt`, `mutant-origin.txt`, `source-manifest.json` |
| Ruff, 11 changed Python files | **All checks passed!** Final test oracle extension also linted | `ruff-final.txt`, `final-test-lint.txt` |
| Ruff format --check, 11 final files | **`11 files already formatted`** (exact output) | `final-format.txt` |
| Mypy, 10 changed production modules | **Success: no issues found in 10 source files** | `mypy.txt`; production bytes unchanged afterwards |
| Targeted mutants on copied source, one command at a time | **10/10 killed** by intended assertions, no survivor | `mutants.json` and per-ID logs |
| Source/scope self-review | Projection keeps all non-generation fields; unknown codes fail closed; preserved status/credential redaction; IPC thread joined; no schema/profile defaults changed; hash closures remain valid | `source-manifest.json`, `stale-scopes.json`; no hardware/quality claim |

### Targeted mutants

| ID | Changed guard/line | Killing regression |
|---|---|---|
| N1-http | Restore Qwen full listener hash | Edit HTTP five-state invariance |
| N1-flux-http | Restore sibling FLUX full listener hash | Same invariance, FLUX branch |
| N1-current-projection | Remove generation exclusion from common projection | Exact Edit/shared field projection |
| N1-recorded-projection | Keep generation in recorded snapshot | Served snapshot invariance (4 failed, 1 passed) |
| N1-producer | Restore full served report snapshot | Frozen producer-site projection assertion |
| N2-vocabulary | Remove setup_required from shared vocabulary (pre-fix class) | Real SDK preserves setup_required 503; observed transport_failed 502 kills |
| N2-emitter-guard | Disable server vocabulary guard | Unknown code must become runtime_failed 500 |
| N3-parent | Remove output_mode_unsupported parent allowlist entry | In-memory framed error must retain precise code |
| N3-status | Remove explicit output-mode 502 | Worker/service status assertion |
| N4-transformer | Remove transformer_gguf_path listener field | Independent transformer field binding assertion |

### not_run and residuals

- No full suite, GPU/model loading/downloads/external network/provider calls, live generation, external SGLang/vLLM, multi-GPU, quality/performance acceptance, or smoke script execution: unauthorized/unavailable CPU-only scope. Runtime doubles are not live qualification.
- Scope deviation: the broader selection included two existing loopback socket unit cases (`test_live_run_fails_closed_before_any_process_or_output`, `test_port_release_is_polled_until_refused_and_fails_closed_on_deadline`). They should have been excluded under the no-network constraint; both close their test-owned sockets. No external or provider calls occurred.
- The 15 `test_editor_process.py` child-process failures were not rerun (PM exclusion). The untouched `test_flux2_private_http.py::test_windows_venv_launcher_and_real_child_share_the_owned_job` did run once and failed before spawning at `project_editor_python`: worktree `.venv` absent. Its actual child body remains not_run; no environment/ownership code changed and no workaround was attempted.
- Seven skips: four absent pinned tokenizer tests in `test_qwen21_editor.py`; Linux procfs case and absent ignored diagnostic replay in `test_flux2_private_http.py`; Windows directory-symlink privilege case in `test_loopback_test_security.py`. Exact names/reasons are in `regression.txt`.
- Hypothesis explore and original/fix1 mutants R1/R2: not_run, unchanged grammar and unchanged already-killed guards; this follow-up mutates only its changed paths and N4.
- Pinned WeeLLM f9330d1 vs installed de0fa799 remains the accepted phase-2 GPU qualification residual; this follow-up adds no new external API assumption.

### Stale evidence scopes

Every hash-scoped source byte change requires source evidence refresh at the planned qualification batch; no old run, bound digest or config pin was rewritten. Exact changed-file overlap is in `.tmp/genqi21-n14/stale-scopes.json`:

- Qwen BASE, SERVICE and HTTP implementation scopes; Qwen/FLUX HTTP configuration scopes now intentionally omit generation policy.
- Editor concurrency and FLUX service-concurrency SERVICE scopes; FLUX private HTTP IMPLEMENTATION scope.
- Served Images Edit MICRO_BATCH and CAPACITY_ONE scopes; Gemini reference IMPLEMENTATION scope; generation's 179-file implementation closure.
- Correction route facts now omit generation state. Schema/profile serialization and golden root pins are unchanged; the golden tests passed. Already-stale r2-final reports remain unsuitable baselines.

### Exact PM file list

- `src/image_correction/config.py`
- `src/image_correction/editor_process.py`
- `src/image_correction/editor_service.py`
- `src/image_correction/flux2_private_http.py`
- `src/image_correction/image_generation.py`
- `src/image_correction/image_generation_client.py`
- `src/image_correction/images_edit_qualification.py`
- `src/image_correction/images_edit_served_evidence.py`
- `src/image_correction/qwen21_qualification.py`
- `src/image_correction/wp8_live_process.py`
- `tests/unit/test_image_generation_followup.py`
- `tasks/R3_GEN_QI21_TASK.md`

### Handoff

- **Current status:** READY for CPU/source delta review. N1-N4 fixed and ten mutants killed; the one untouched missing-venv test remains explicitly environment-blocked, not claimed passing.
- **What was already done:** generation-state isolation across Edit evidence paths; shared code/status boundary; precise parent error; complete listener inventory regressions; source/type/lint checks and owned copied-tree mutation checks.
- **What the next agent must do:** PM review/integration and qualified GPU evidence refresh under the pinned runtime batch; run the environment-blocked ownership case in its valid project environment when scheduled. No commit/push was made.
- **What must not be repeated:** full suite or the excluded 15 child cases here; already-killed R1/R2; this round's unchanged-byte checks; using old r2-final reports as a baseline or reporting doubles as live inference.

Owned cleanup: removed 1418 files / 204,117,711 bytes (copied source, basetemps, mypy/ruff/Hypothesis caches and helper scripts); kept only cited small reports under `.tmp/genqi21-n14/`. No links/junctions traversed. All owned command sessions completed; no detached server/worker was started; the in-memory IPC thread joined and existing socket fixtures closed. Previous cited attempt/fix reports and pre-existing shared caches were untouched. Details: `.tmp/genqi21-n14/cleanup.json`.
