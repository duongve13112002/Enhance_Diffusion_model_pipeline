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
| RGB / encoding | Diffusers `image_processor.py:128-148,778-786`; installed Pillow `PngImagePlugin.py:1328-1393`, `JpegImagePlugin.py:663-710`, `WebPImagePlugin.py:283-318` | raw | Explicit PNG compression, JPEG quality/subsampling and WebP quality/lossless/method; refuse non-RGB instead of adding a background. Real Pillow synthetic-image tests. | source-verified / CPU experiment |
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

Retained literals: **configurable** = every field/profile value above and existing shared settings; **protocol-bound** = OpenAI JSON route/field/error/schema names, b64-only response, versioned internal generation envelope, required response fields, no retries/redirects, fixed refusal text, identifier/hash grammars and signed64 nonnegative seed envelope; **artifact-bound** = registered Qwen bundle/pins/classes, raw T2I/system template, geometry multiple32, RoPE8192, selected pipeline argument names, RGB PIL output; **safety-bound** = parser/depth/body ceilings, strict unique-key/type checks, no NUL/reserved tokens/truncation, one native invocation per transient core, bounded admission/deadlines, late-work retention, authenticated remote HTTPS and read-only credential tracing refusal, PNG optimize=False preserving declared compression; **test-only** = doubles, synthetic images, temporary report GPU-live tags, dummy keys and golden pins; **defect** = no retained known defect in the changed production path. Float32 memory/quality/resource effects remain unqualified, not an implicit fallback.

## Pre-mortem: 18 tracked attack rows

The supplied count was corrected by PM from 19 to 18. Proposed catalogue test names were mapped to real tests. The catalogue?s separate generation weights/task, fixed n=1, mandatory request seed, required quality field and signed-receipt proposals are not approved semantics; decision 188a and the brief?s configured defaults/bounded n govern. No signature or quality acceptance is invented.

| Attack ID | Fail-closed invariant / tracked CPU test |
|---|---|
| ATK-MOD-01 | Shared approved unified bundle only; `test_editor_package_identity.py::test_a_gguf_identity_is_only_the_approved_bundle`, `test_qwen21_artifacts.py::test_runtime_bundle_rejects_unapproved_manifest_identity`; active managed four-label refusal test. |
| ATK-MOD-02 | Exact component closure; `test_qwen21_component_mapping.py::test_vae_closure_requires_exact_official_headers`, transformer/text-encoder rejection tests; existing `test_qwen21_editor.py::test_runtime_component_verification_fails_closed`. |
| ATK-MOD-03 | Registered quantization/key mapping only; `test_qwen21_component_mapping.py::test_unimplemented_quant_markers_fail`, package identity rejection tests. |
| ATK-PRO-01 | JSON only/no image or mask; `test_endpoint_contract_and_shared_generation_edit_admission`, `test_request_refusals`. |
| ATK-PRO-02 | Canonical/multiple32/bounded geometry; `test_request_refusals`, `test_size_grammar_property`. |
| ATK-PRO-03 | No common runtime mapping assumption; `test_external_unverified_field_mapping_refused`, `test_evidence_identity_policy_source_deployment_and_class`, managed identity/endpoint refusal. |
| ATK-PRO-04 | Explicit configured seed, bounded n and seed+n-1; `test_seed_property`, `test_request_refusals`, real-adapter text-only n/seed call test. |
| ATK-CFG-01 | Every field required/overridden/refused; required-field, configuration override/bounds, encoder tests and real-adapter arguments. Shared pinned scheduler remains inherited. |
| ATK-CFG-02 | Explicit bfloat16/float32 with selected-device support/no fallback; `test_precision_guard_uses_configured_device`, configuration/request refusal tests, active safetensors refusal and unchanged disabled Edit blocks. |
| ATK-RES-01 | Profile geometry/resource envelope before compute; request oversized refusal, active listener envelope, explicit disabled dev profile. No new 8GB-fit claim. |
| ATK-RES-02 | Shared GPU lease; `test_generation_gpu_lease_conflict_releases_slot`. |
| ATK-RES-03 | Timeout/cancel retain ownership; `test_generation_timeout_keeps_admission_until_cleanup`, `test_generation_http_cancellation_drains_owned_runtime`, worker success/failure/unload and client cancel/close, including cancellation while close waits/drains. Real child lifecycle scenarios blocked by the worktree interpreter path are not claimed passed. |
| ATK-EVI-01 | Request/identity/format/geometry/output byte SHA receipt; `test_worker_envelope_binding_and_output_geometry`, client enhanced round-trip. Policy/qualification binds shared settings rather than a fictitious signature. |
| ATK-EVI-02 | Exact source/policy/deployment/identity, duplicate-key/type refusal; evidence loader tests, current-runtime-before-advertisement/compute and independent AST closure equality; existing Edit scope tests. |
| ATK-SEC-01 | Inherited listener key/TLS gate and validated remote client; endpoint authentication, client security refusals, managed inbound-key regressions in importer follow-up. |
| ATK-SEC-02 | No reflected body/header/exception above boundary; SDK response-boundary, fixed-error and pool DEBUG refusal tests. |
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
