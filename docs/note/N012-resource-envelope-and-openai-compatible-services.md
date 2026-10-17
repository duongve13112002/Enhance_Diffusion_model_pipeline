# N012: Resource envelope and OpenAI-compatible service profiles

Status: approved implementation evidence; live external-provider validation remains open.

## Identification

- ID: N012
- Owner: project manager
- Created: 2026-09-19
- Updated: 2026-09-19
- Affected scope: managed editor resource admission and external VLM, embedding and image-edit provider profiles

## Question and purpose

Define a configurable startup resource envelope for the managed diffusion editor and a protocol boundary that can call independently deployed vLLM, vLLM-Omni or SGLang services through OpenAI-compatible endpoints. The design must remain external-host compatible, fail before model allocation when local capacity is unsafe and never infer capabilities merely from a successful HTTP response.

## Sources and evidence

- vLLM-Omni Image Edit API, latest documentation accessed 2026-09-19: <https://docs.vllm.ai/projects/vllm-omni/en/latest/serving/image_edit_api/>. Documentation evidence: `POST /v1/images/edits` uses multipart input and an OpenAI-style base64 response. It exposes image, reference and mask fields, but explicitly warns that model-specific unsupported parameters can be ignored.
- vLLM OpenAI-compatible server, latest documentation accessed 2026-09-19: <https://docs.vllm.ai/en/latest/serving/openai_compatible_server/>. Documentation evidence: Chat Completions and `/v1/embeddings` are supported for compatible generation and embedding models; endpoint availability remains model/task dependent.
- SGLang Diffusion overview, main-branch documentation accessed 2026-09-19: <https://github.com/sgl-project/sglang/blob/main/docs/docs/sglang-diffusion/index.mdx>. Documentation evidence: SGLang Diffusion exposes an OpenAI-compatible server for supported image/video pipelines.
- SGLang Qwen Image Edit cookbook, main-branch documentation accessed 2026-09-19: <https://github.com/sgl-project/sglang/blob/main/docs/cookbook/diffusion/Qwen-Image/Qwen-Image-Edit.mdx>. Documentation evidence: the official OpenAI Python client calls `client.images.edit` against a configured `/v1` base URL. The published example is specific to a supported Qwen Image Edit deployment and does not prove other model families.
- SGLang image API source, main branch inspected through the official repository on 2026-09-19: <https://github.com/sgl-project/sglang/blob/main/python/sglang/multimodal_gen/runtime/entrypoints/openai/image_api.py>. Source evidence: `/edits` accepts multipart image inputs plus an optional mask and diffusion controls. This is interface evidence, not live compatibility evidence for FLUX.2 or the current project adapter.
- Current project source: `src/image_correction/config.py`, `editor_client.py`, `qwen_client.py`, `editor_service.py`, `resource_envelope.py`, `openai_embeddings.py`, `openai_images_editor.py` and `external_openai_services.py`. Code inspection initially found only external Qwen/project-editor transports and fixed FLUX budgets. S5-13/S5-14 now add resource admission and separate Embeddings/Images Edit adapters; live remote compatibility remains unverified.

## Findings

1. A single generic “OpenAI-compatible” switch is insufficient. VLM, embedding and editor services use different routes and payloads: Chat Completions, Embeddings and Images Edit respectively. Each needs a versioned protocol profile and a capability probe.
2. vLLM-Omni and SGLang both document `client.images.edit` compatibility for selected diffusion models. That supports a shared OpenAI Images adapter, not a claim that every model accepts masks, references, strength or backend extensions.
3. vLLM-Omni explicitly permits unsupported model-specific fields to be silently ignored. The project must therefore probe required behavior and compare returned capability identity before sending a production edit. HTTP success or valid base64 is not mask-capability evidence.
4. External services own their model paths, GPUs, RAM/VRAM and lifecycle. This project configures only HTTPS endpoint identity, authentication, request bounds, concurrency/deadlines and accepted capabilities for them. Repository-local artifact rules still apply to local request staging and retained outputs.
5. The managed editor should use a reusable resource-envelope model. Proposed defaults are the user-suggested 1 GiB physical VRAM minimum, 4 GiB physical RAM minimum and 0.85 maximum fraction of detected total capacity. These are profile defaults, not source literals.
6. RAM budget should cover the owned process tree. VRAM limits should be evaluated per selected device/worker rather than hiding an undersized device behind aggregate multi-GPU capacity. A sharded backend must report and validate its distinct per-device plan.
7. Startup discovery and effective-budget calculation happen before model load. A host below a configured physical minimum returns a readiness/setup failure. A requested budget above the configured fraction is reduced with structured warning evidence. The user selected fail-closed option A on 2026-09-19: a requested budget below the configured minimum is rejected and is never increased implicitly.
8. Total-capacity percentage is only an upper bound, not proof that memory is currently free. Admission must also account for observed available memory or a configured reserve and fail safely rather than claiming that a clamp reserves memory.

## Decision impact and tradeoffs

- Add a reusable validated resource-envelope schema and platform adapters for Windows/Linux RAM plus NVIDIA GPU discovery. Keep all minimums, fractions, reserves, requested budgets and adjustment policy in configuration and explicit profiles.
- Apply the first runtime implementation to the managed diffusion editor. Reuse the contract for later managed VLM/embedding services only after their own backend-specific validation.
- Add separate external provider kinds for OpenAI Chat Completions, Embeddings and Images Edit. An endpoint profile identifies the protocol and extensions; it does not identify or own the remote implementation.
- Preserve the current project-native editor wire contract. The OpenAI Images adapter is another external transport, not a replacement for richer project capability and evidence fields.
- Require HTTPS and an opaque project-local credential for non-loopback endpoints. Local loopback development remains explicit and cannot silently fall back to a public OpenAI endpoint.
- Record capability probe results and reject silent parameter loss. Do not forward arbitrary backend extensions without an allowlisted schema.

## Approved configuration direction

- Managed editor resource policy: `minimum_host_ram_gb`, `minimum_device_vram_gb`, `maximum_ram_fraction`, `maximum_vram_fraction` and `resource_probe_timeout_seconds`, plus the existing requested RAM/VRAM budgets and VRAM reserve. Defaults live in explicit profiles: 4 GiB RAM, 1 GiB VRAM and 0.85 maximum fractions. **Superseded by B3** (R3-SERVICE-RESOURCES): the budgets are integer bytes in the shared `resources` block, the minimums and fractions are removed (refused by name), and admission refuses rather than clamps ([configs/README.md](../../configs/README.md), "Shared resources block").
- Requested RAM/VRAM below its configured minimum is invalid. Maximum fractions default to 0.85; a configured value above 1.0 emits structured warning evidence and normalizes to 1.0 rather than failing, while non-finite or non-positive fractions are invalid. Requested values above the effective detected-capacity fraction are clamped downward with structured non-secret evidence. Current available capacity below the resulting effective budget is a readiness failure rather than another silent quality-changing clamp.
- VRAM evaluation is per selected device. The smallest effective per-device result bounds each independent worker; a backend-specific sharding plan must expose and validate its own per-device allocation.
- External protocols remain distinct: `openai_chat_completions`, `openai_embeddings` and `openai_images_edit`. They share endpoint/authentication safety rules but not payload schemas or capability claims.

## Implemented validation and review

- Managed editor admission runs before artifact verification in normal service, direct live-smoke and concurrency-qualification paths. Host RAM is an aggregate service budget divided across model workers; VRAM uses one common smallest-device budget derived before free-memory checks. NVIDIA output is streamed into a hard cap and every post-launch failure kills/reaps the child. Managed CUDA rejects ambient GPU visibility remapping and conflicting device order until an explicit physical/logical identity map exists; clean child workers use PCI-bus ordering.
- OpenAI Embeddings and Images Edit profiles map every operational value through central validated configuration. Both clients require capacity of at least two, reject overload before expensive preflight, load one credential at runtime transport construction, reject ambient SDK configuration, retain active ownership through response parsing and close only after active or detached work drains. Async local validation uses one-shot workers; the configured timeout applies to provider transport, not bounded local validation.
- Images Edit requires hash-bound capability evidence for exact endpoint/model/capability/canvas identity. Fixed output dimensions are evidence-bound; cancellation and provider idempotency are rejected because this transport does not implement them.
- Independent CPU review reproduced and then closed unsafe admission bypasses, aggregate host overcommit, asymmetric-device false rejection, unbounded probe capture, probe-child cleanup, GPU-identity ambiguity, non-finite evidence, schema trimming, hostile Sequence materialization, ambient SDK override, chained-exception disclosure, capacity-one serialization, unbounded waiter admission, capability overstatement, unbound fixed geometry, credential-worker residue, cancellation-suppressing transport ownership and early-close parsing races. The authoritative configuration audit and regression suite record the corrected behavior.

## Validation still required

- Physical Windows/Linux resource discovery under production launch conditions; injected CPU adapters cover below-minimum failure, clamps, pressure, asymmetric devices and no-loader behavior but do not reserve memory after probing.
- Live protocol qualification against the explicitly selected external endpoint/model. CPU contract tests cover the official SDK call shape, strict identity, bounded responses, authentication, overlap, overload and lifecycle without making a network call.
- Separate live tests against explicitly selected vLLM/vLLM-Omni/SGLang deployments. No such remote live service was called during this research.
- Physical multi-GPU, Linux/H200 and production load evidence remain not run.

## Index update

This note is registered in `docs/note/README.md` and feeds the user-authorized S5-13/S5-14 implementation in `tasks/IMPLEMENTATION_PLAN.md`.
