# N004: Project-Local Service Runtime and Quality Gates

Status: architecture baseline with Sprint 2/3 implementation and Windows live evidence; later services remain evaluation work. Owner: project PM. Created: 2026-09-11. Updated and accessed: 2026-09-12. Supersedes no earlier note.

## Question and purpose

How should the Qwen VLM, SAM 3, embedding and image-edit workloads interoperate as managed or external services while every client-side and project-managed artifact remains under this repository root? Which runtimes are credible candidates, and what evidence is required before any compatible backend is accepted?

The user first described separate project-managed microservices, then clarified that any stage may call a compatible externally deployed service and self-deployment is optional. The project-root rule applies to every client-side or project-managed artifact; it does not imply ownership or relocation of an external service's independently managed infrastructure.

## Sources and evidence

The following official documentation and project sources were inspected on 2026-09-11:

- [Qwen3.5-2B model card](https://huggingface.co/Qwen/Qwen3.5-2B): base model capabilities; not evidence for an arbitrary 2-bit GGUF conversion.
- [llama.cpp multimodal documentation](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md) and [server documentation](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md): GGUF plus a matching multimodal projector and OpenAI-compatible serving. Multimodal support still requires exact-pair validation.
- [vLLM GGUF documentation](https://docs.vllm.ai/en/latest/features/quantization/gguf/): GGUF support is experimental/under-optimized and handled through a plugin; tokenizer conversion limitations remain.
- [vLLM pooling and embedding documentation](https://docs.vllm.ai/en/stable/models/pooling_models/) and [embedding endpoint](https://docs.vllm.ai/en/latest/models/pooling_models/embed/): supported embedding/pooling service patterns, not proof of a performance advantage for this workload.
- [Hugging Face Text Embeddings Inference](https://github.com/huggingface/text-embeddings-inference): dedicated text-embedding serving with batching and observability.
- [Transformers SAM 3 documentation](https://huggingface.co/docs/transformers/v5.17.0/en/model_doc/sam3): `Sam3Model`, `Sam3Processor`, text/box inputs, feature reuse and postprocessing in the required Transformers backend.
- [vLLM-Omni Image Edit API](https://docs.vllm.ai/projects/vllm-omni/en/stable/serving/image_edit_api/): one model per server, image-edit endpoint, optional `mask_image`, and explicit warning that parameters are passed through with minimal model-specific validation and may be silently ignored.
- [stable-diffusion.cpp edit documentation](https://github.com/leejet/stable-diffusion.cpp/blob/master/docs/edit.md) and [server API](https://github.com/leejet/stable-diffusion.cpp/blob/master/examples/server/api.md): a separate local editor candidate with image/edit routes whose actual mask behavior still needs preset-level tests.
- [Gemini image generation and editing](https://ai.google.dev/gemini-api/docs/image-generation): hosted semantic image editing; no evidence of a project-controlled hard pixel mask.
- [W3C Trace Context](https://www.w3.org/TR/trace-context/): interoperable trace propagation between services.
- [OWASP XML External Entity Prevention](https://cheatsheetseries.owasp.org/cheatsheets/XML_External_Entity_Prevention_Cheat_Sheet.html): safe XML parser configuration for upstream prompt envelopes.
- [Hugging Face user access tokens](https://huggingface.co/docs/hub/en/security-tokens) and [authentication API](https://huggingface.co/docs/huggingface_hub/main/package_reference/authentication): fine-grained/read tokens and supported direct `token=` interfaces; global login persists credentials and is not selected here.
- [Gemini API key documentation](https://ai.google.dev/gemini-api/docs/api-key): supported explicit Python `genai.Client(api_key=...)` authentication. The project selects a Python-loaded secret file instead of a global environment variable.

Documentation and source inspection are not live inference, memory, quality or latency evidence.

## Proposed service topology

```text
Correction Orchestrator
  |-- VLM service          Qwen3.5-2B GGUF + matching mmproj via llama.cpp
  |-- Segmentation service Sam3Model + Sam3Processor via Transformers
  |-- Embedding service    TEI or vLLM, selected after benchmark
  `-- Editor service       local runtime/checkpoint selected after A/B evaluation

All client-side and project-managed code, environments and artifacts remain under <project_root>; compatible external infrastructure stays externally owned.
```

Provider-neutral adapters isolate application logic from runtime-specific APIs. Separate services may use different ports, processes, environments and lifecycle policies, but no service may write to the user home, system temporary directory, global cache or another project.

The pipeline may call any compatible managed or external service for every stage; self-deployment and localhost are never architectural requirements. Interoperability depends on the same versioned request/response contract, capability and concurrency discovery, deadlines, bounded payloads, authentication and truthful provenance. External services must not rely on this project's filesystem paths, and the project must not claim ownership of their remote models, caches or runtime artifacts. All client-side request artifacts, caches, temporary files and outputs remain project-local. A configured service is authoritative for that stage; there is no silent provider or public-cloud fallback.

Service isolation does not automatically require duplicated virtual environments. The user-approved default is the shared project root `.venv` when exact dependency resolution and native ABI checks pass. Preserve service-specific requirement profiles, model/cache/temp/build/run ownership and subprocess boundaries. Split to `services/<name>/.venv` only when a demonstrated dependency/ABI conflict, independently deployable package or security boundary requires it; record the evidence rather than pre-emptively duplicating packages.

### Proposed monorepo layout

```text
<project_root>/
  services/
    orchestrator/
    qwen_vlm/
    sam3/
    embedding/
    local_editor/
  models/<service>/
  .venv/ or services/<service>/.venv/
  .cache/<service>/
  .tmp/<service>/
  wheelhouse/<service>/
  build/<service>/
  runs/<run_id>/
```

All configurable project paths must be normalized, resolved and checked for containment after symlink/junction resolution. An outside path is an error, not an external-service mode. System drivers and an externally managed GPU runtime are inspected prerequisites rather than project artifacts.

## Runtime recommendations

| Workload | Baseline candidate | Decision state | Reason |
|---|---|---|---|
| Qwen3.5-2B 2-bit GGUF VLM | `llama-server` | Implemented; planner quality limited | Exact model/projector/runtime pins, managed/external transport and two-slot concurrency are verified on Windows; it is not the sole production requirement planner. |
| SAM 3 | Dedicated Python/Transformers service | Implemented | Exact `Sam3Model`/`Sam3Processor` snapshot, managed/external contract, batching and transient cleanup are verified on Windows. |
| Text embeddings | TEI or vLLM | Evaluate | Both are service options. Model quality, multilingual behavior, dimension, normalization, throughput and 8GB compatibility must be benchmarked. |
| Multimodal embeddings | vLLM or a dedicated HF service | Evaluate only if needed | Image retrieval may help identity/viewpoint search, but it adds model residency and index cost. |
| Local image editor | vLLM-Omni or stable-diffusion.cpp candidate | Not selected | Runtime API presence does not establish image quality, reference behavior, hard-mask execution or pixel preservation. |
| Gemini editor | Hosted Gemini adapter | Required separate capability profile | Semantic guide behavior cannot be advertised as hard-mask or pixel-exact support. |

Do not make vLLM the universal runtime. vLLM is credible for selected embedding or supported image-generation models, while the user's GGUF VLM requirement currently aligns better with llama.cpp. vLLM-Omni is a separate image pipeline, not an automatic property of a vLLM text server.

## Common service contract

Each service should expose liveness, readiness and capability discovery separately. A proposed `GET /v1/service-info` response includes:

```json
{
  "contract_version": "1",
  "service_type": "vlm",
  "status": "ready",
  "runtime": {
    "name": "llama.cpp",
    "version": "pinned-build",
    "build_revision": "immutable-revision"
  },
  "models": [
    {
      "logical_id": "qwen-audit",
      "artifact_revision": "immutable-revision",
      "artifact_manifest_sha256": "sha256",
      "capabilities": ["vision_chat", "json_schema"],
      "limits": {"max_images": 1, "max_input_bytes": 8388608}
    }
  ],
  "execution": {
    "device_ids": [0],
    "concurrency_limit": 1,
    "queue_depth": 0,
    "artifact_ownership": "project_managed"
  }
}
```

Do not expose absolute paths, credentials, environment dumps or private image data. Requests should include `request_id`, `run_id`, stage, idempotency key, deadline, expected logical model/revision and required capabilities. Send image bytes or a validated project-owned blob ID/hash; do not send an arbitrary client filesystem path.

### Mandatory multi-request concurrency

Every VLM, segmentation, embedding and editor service must admit multiple bounded concurrent requests and prove that eligible independent work does not always execute strictly one-by-one. Acceptable execution evidence is compatible dynamic micro-batching on one GPU, overlapping backend requests with separate safe slots, and/or dynamically assigned parallel workers. Queue acceptance by itself is not concurrency.

Expose at least admission limit, active requests, queue depth, maximum/current batch size, batch window, worker/device ownership, overload/backpressure result and effective concurrency mode. Deadlines and cancellation remain request-scoped. One request completing, failing or being cancelled must not stop a process/model still leased by other in-flight work. Stop/unload after the final in-flight/runnable item drains; a small bounded batch-formation window is active scheduling, not idle warm residency.

Concurrency strategy by service:

- Qwen/llama.cpp: verified `--parallel` slots plus concurrent HTTP calls and a shared reference-counted supervisor lease. The current delivered profile is not compliant because `server_parallel_slots=1`, `max_concurrent_requests=1` and per-request stop behavior have no overlap evidence; Sprint 3 must retrofit and test it.
- SAM 3: concurrent admission with compatible image/query micro-batches on one GPU and dynamic per-device workers when multiple GPUs exist. Job-scoped vision features may be reused but not retained idle.
- Embeddings: dynamic text/image batching is expected; service acceptance requires observed batch/throughput evidence rather than a nominal async endpoint.
- Editors: parallel independent workers/calls only within measured memory/provider limits and idempotency guarantees. A backend that cannot batch/overlap must advertise its lower capacity or unsupported concurrency rather than silently serializing.

Domain responses need enough evidence for replay:

- VLM: model/runtime revision, prompt revision, image count and usage.
- SAM: source hash/canvas, RLE masks, pixel XYXY boxes, scores and processor revision.
- Embedding: model revision, dimension, normalization, truncation/token counts and index compatibility ID.
- Editor: raw candidate bytes, source/reference hashes, actual mask mode, model/preset revision, seed/effective parameters and server-side postprocessing disclosures.

## Capability gates

Distinguish:

- **Liveness:** the process responds.
- **Readiness:** the exact model, tokenizer/processor/projector and runtime loaded successfully.
- **Capability:** a versioned test proves the requested input, reference, mask, geometry and preservation behavior.
- **Quality:** a labelled evaluation proves acceptable correctness and naturalness.
- **Performance:** a target-machine benchmark establishes memory, latency and throughput.

HTTP 200 or valid JSON proves transport only.

### Qwen GGUF gate

Pin the exact GGUF quantization, publisher/revision/hash, matching `mmproj`, llama.cpp build, context/image limits and chat template. Send the same question with two meaningfully different images and verify that the structured response changes appropriately. Record cold/warm latency, RAM/VRAM, schema failures and visual grounding errors. If this fails, advertise `vision_chat=false`; do not substitute another model silently.

### Editor and `pixel_exact` gate

An API field such as `mask_image` or `native_mask` proves transport, not execution or outside-mask preservation. The same checkpoint/runtime/preset must pass:

- empty and full mask tests;
- white/black polarity and alpha/grayscale tests;
- source/reference ordering tests;
- unchanged/no-op test;
- localized addition/removal tests;
- boundary, shadow, reflection and leakage checks;
- exact canonical RGB comparison outside frozen support.

For strict `pixel_exact`, pass only when every pixel outside frozen support is unchanged. If a backend ignores the mask, performs undisclosed paste-back or cannot meet this invariant, return `unsupported` or `needs_review`. Do not composite source pixels onto the result to manufacture a pass.

vLLM-Omni currently documents `mask_image` but also states that parameters receive only minimal model-specific validation and unsupported parameters may be silently ignored. Therefore its mask capability remains unproven until tested for the chosen model/preset.

### Retrieval gate

Pin the embedding model revision, dimension, normalization, tokenizer, taxonomy revision, source record revisions and index manifest. Evaluate Vietnamese and English prompts, tags, JSON/XML-derived requirements, sibling variants, obsolete standards, negation and hard rights/applicability conflicts. Do not use cosine similarity as calibrated correctness confidence.

## Resource profiles

### Windows 11 development machine

Confirmed hardware is 32 GB system RAM and one RTX 5070 with 8 GB VRAM. Avoid keeping incompatible Qwen, SAM and editor models resident simultaneously. This stage-residency limit does not permit an active service to process all independent client calls strictly sequentially: use bounded micro-batching/parallel slots within the resident service and switch heavy stages only when dependencies require it. Separate service processes do not automatically release VRAM; the orchestrator needs explicit lifecycle or managed-process control.

### Single H200 deployment

The target is one H200 GPU, not a multi-GPU node. Service isolation remains useful, but concurrency must be established from actual model residency, memory and p50/p95 latency evidence. A multi-worker queue improves independent-job throughput only when capacity permits; it does not justify splitting coupled scene edits or claiming model sharding.

## Retry, idempotency and security

- Retry bounded read-only VLM, segmentation and embedding requests only while the deadline remains and the same request hash/idempotency key is used.
- An editor timeout has unknown completion state. Retry only when the service provides deduplication or result lookup for the same idempotency key; otherwise return an explicit unresolved state.
- Apply payload limits, bounded queues, backpressure, circuit breakers and OOM classification. Never retry OOM indefinitely.
- Keep endpoints private. Use authenticated transport across hosts, least-privilege service identities and redacted structured logs.
- Do not enable filesystem/tool execution on a model server. Model outputs cannot choose endpoints or paths.
- Preserve trace IDs without logging full prompts, image bytes, credentials or sensitive reference data.
- Parse JSON/XML/tag prompt envelopes as untrusted content; XML external entities and network resolution remain disabled.

### Opaque project-local credential files

Store only credential-file paths in configuration. The actual ignored files are `.secrets/huggingface.token` and `.secrets/gemini.api-key`. Agents, shell commands, manifests and review tooling do not read, display, search, copy or hash their contents. A Python loader inside the relevant component reads only its credential at runtime, avoids logging/representation/global export and passes it directly to the supported SDK argument. The authorized bootstrap component uses the Hugging Face token only to acquire the gated project-local snapshot; normal SAM inference is local-only and receives no token. The Gemini adapter receives only the Gemini key, never the Hugging Face token.

Avoid `huggingface_hub.login()` for this workflow because its documented purpose includes persisting authentication for other Hub components and optionally Git credentials. Use the loaded value directly through the pinned Hugging Face/Transformers `token=` path and keep every resulting download/cache artifact inside the project. For Gemini, initialize `google.genai.Client(api_key=loaded_value)` only after cloud permission passes.

### Stop-on-idle resource ownership

Every project service must expose or participate in a lifecycle that starts/loads on demand and unloads/stops when its owned queue has no runnable or in-flight task. Cleanup covers CPU workers, RAM-heavy objects, shared/pinned memory, GPU allocations, file handles and subprocesses after success, failure, timeout, cancellation and tests. A warm pool is disabled by default and requires a user-approved profile with explicit resource budgets and an idle timeout.

For Python/CUDA backends whose native allocators or kernels cannot be reliably reclaimed or interrupted inside a persistent process, managed mode isolates heavy inference in a transient supervised child. Logical model-reference deletion, garbage collection, allocator cache clearing and scheduler-thread exit are not process-release evidence. The control plane may remain lightweight; each compute generation must exit and be reaped after its batch/drain, with bounded forced termination for timeout/OOM/corrupt IPC and OS ownership guards that prevent orphaned workers on Windows and Linux. External infrastructure remains externally owned and its teardown is `external_unverified` unless the provider contract supplies independently validated lifecycle evidence.

## Local editor evaluation plan

Do not select an editor from a feature list. Run the same frozen test set through each candidate adapter and score:

1. Mandatory requirement completion for object, attribute, count, identity, relation, event, global and negated requirements.
2. Reference-role adherence and `do-not-transfer` violations.
3. Pixel-exact or semantic preservation according to the selected policy.
4. Blinded human naturalness review.
5. Failure honesty: unsupported, review, incomplete and timeout behavior.
6. 8GB and H200 memory, cold/warm latency and queue behavior.

The local editor checkpoint/runtime remains an open decision until this evaluation is run. Gemini and local evidence must be reported separately.

## Decision impact and tradeoffs

The monorepo service topology adds process management and lifecycle complexity but keeps runtime choice, crash isolation and scaling independently configurable. Strict project-local storage is reproducible and privacy-friendly, but tools that cannot redirect all caches/build/temp artifacts are disallowed. Strict `pixel_exact` may make many generative backends unsupported; this is an honest capability boundary, not a reason to weaken the metric silently.

## Validation still required

- Implement containment checks and project-local environment/cache/temp/build bootstrap.
- Pin and smoke-test the exact Qwen GGUF/projector pair.
- Benchmark text and optional multimodal embedding candidates.
- Implement service-info and domain contract tests.
- Evaluate local editor runtimes/checkpoints with the frozen quality matrix.
- Run CPU contract tests, then separate RTX 5070, H200, Gemini and local-editor live tests.

No dependency was installed, no model was downloaded and no runtime or API was called for this note.
