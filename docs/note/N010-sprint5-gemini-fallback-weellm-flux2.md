# N010: Sprint 5 Gemini Fallback and WeeLLM FLUX.2 Qualification

Status: approved implementation direction; Sprint 5 implementation was authorized on 2026-09-13. Package/model acquisition and provider calls remain separately gated by the exact controls below. Owner: project PM. Created and accessed: 2026-09-13. This note extends N009 without superseding its Gemini Interactions diagnosis.

## Question and purpose

Can `gemini-3.1-flash-lite` serve as an infrequent production fallback planner after Qwen3.5-2B, can a GPT-5.6 Luna Codex subagent safely simulate that role during evaluation, and should WeeLLM plus FLUX.2 Klein 4B become the third editor path for the 8 GB development profile?

This note supports Sprint 5 scope, provider ordering, call accounting, editor capability declarations, dependency/artifact selection, concurrency, lifecycle and live acceptance. The initial sections record research and source inspection; the implementation/live section below records later controlled execution. No agent or shell tool read credential contents.

## User-confirmed direction

- Qwen3.5-2B remains the main VLM. A fallback must never hide or replace its retained failure evidence.
- The Sprint 5 Gemini image-edit qualification ceiling is five logical calls. The separate optional Gemini planner fallback ceiling is three logical calls. Both roles use the same crash-safe ledger because they share Google project quota.
- `gemini-3.1-flash-lite` may be used sparingly with the same Gemini credential when Qwen remains unusable after the bounded Qwen sequence.
- A GPT-5.6 Luna subagent may simulate a VLM for evaluation evidence, not as a production service.
- The selected FLUX artifact direction is the storage-first GGUF pair: FLUX Q4_K_M plus Qwen3-4B Q5_K_M, with only the required VAE, tokenizer, scheduler and configuration components acquired.
- FLUX.2 Klein becomes the primary local native-mask editor direction. SDXL remains available as an optional backend selected explicitly through editor-service configuration; it is not an implicit fallback.

## Sources and evidence

- Google's [Gemini 3.1 Flash-Lite model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite), [structured-output guide](https://ai.google.dev/gemini-api/docs/generate-content/structured-output), [image-understanding guide](https://ai.google.dev/gemini-api/docs/generate-content/image-understanding), [pricing](https://ai.google.dev/gemini-api/docs/pricing), [rate-limit guide](https://ai.google.dev/gemini-api/docs/rate-limits) and the official [Python SDK](https://github.com/googleapis/python-genai), inspected on 2026-09-13. Evidence type: current official documentation, not live account or quality evidence.
- WeeLLM repository [`Jit-Roy/WeeLLM`](https://github.com/Jit-Roy/WeeLLM) at exact inspected revision `0a60b4d1335d4d79f11bc56d6c17d36be068dc5a`. Evidence type: shallow project-local source inspection; no install or execution.
- Hugging Face model repositories for [FLUX.2 Klein 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B/tree/main), [FLUX.2 Klein 4B GGUF](https://huggingface.co/unsloth/FLUX.2-klein-4B-GGUF/tree/main) and [Qwen3-4B GGUF](https://huggingface.co/unsloth/Qwen3-4B-GGUF/tree/main), inspected on 2026-09-13. Evidence type: repository metadata, file listing, license and hashes; no acquisition.
- Hugging Face Diffusers [FLUX pipeline documentation](https://huggingface.co/docs/diffusers/api/pipelines/flux), inspected on 2026-09-13. Evidence type: official API documentation plus local WeeLLM source comparison.

## Gemini Flash-Lite planner findings

1. The stable model ID is `gemini-3.1-flash-lite`. It accepts text, image, video, audio and PDF inputs, returns text, supports structured output and does not generate images. It is therefore a possible requirement planner/VLM fallback, not an editor.
2. The official async SDK surface can send inline image bytes and request JSON constrained by the project's canonical schema. Schema-conforming JSON remains untrusted: application-owned domain validation must reject missing obligations, invented IDs, unsupported operations, invalid geometry and permission expansion.
3. The same Gemini API credential can select the text planner or image editor model. Google applies rate limits per project rather than per key, so both roles share project capacity and need one durable accounting boundary even if their logical call ceilings are separate.
4. The paid Standard price listed at inspection time for Flash-Lite is USD 0.25 per million text/image/video input tokens and USD 1.50 per million output tokens including thinking. Pricing and active quota are external state and must be checked at execution time. A configured fallback ceiling remains necessary despite the low unit price.
5. Recommended provider order is Qwen normal call, at most one bounded Qwen schema repair or re-evaluation, then at most one Flash-Lite call only for response failure, validation failure or incomplete trusted-ledger coverage. A Gemini timeout, safety block, quota error or invalid result returns review/failure; it does not trigger another silent provider or an editor.
6. Use the existing managed/external provider-neutral service contract. A managed project service may call Google's API but must identify itself as cloud-backed. An external service owns its Google credential and receives only the existing HTTPS service credential from this client.

## Luna simulation boundary

A GPT-5.6 Luna Codex subagent is suitable only for development/evaluation simulation. It is not an application-owned service and provides no deployable HTTP contract, concurrency guarantee, versioned runtime, lifecycle ownership, Windows/Linux deployment parity or production SLA.

The evaluation sequence remains Qwen normal call, at most one bounded Qwen repair/re-evaluation, then one answer-key-blind Luna pass only for an explicitly admitted evaluation case. Luna receives sanitized prompt/image/reference evidence and a redacted Qwen failure summary. Its output is labeled `luna_agent_simulation`, bound to input and schema hashes, reviewed, frozen and replayed through the application. It cannot authorize an edit directly, and same-agent verification is advisory rather than independent evidence.

## WeeLLM and FLUX.2 Klein findings

1. WeeLLM is a beta Python package (`0.1.0`) with real layer-streaming implementations for FLUX.2 Klein's transformer and Qwen3 text encoder. Its mechanism streams blocks from disk to CPU and GPU, evicts blocks after execution and may pin blocks within a configured budget. This is more than a README-only claim.
2. The README reports FLUX.2 Klein 4B at approximately 2.0 GB peak VRAM, 2.3 GB peak RAM and 61 seconds for a 1024-by-1024 four-step image on an RTX 3050. The inspected repository contains no test suite, CI workflow, reproducible benchmark runner or raw benchmark artifact establishing those values. They are upstream author-reported estimates until reproduced on the RTX 5070.
3. The official FLUX.2 Klein 4B repository is Apache-2.0 and approximately 23.7 GB for the full component tree. The WeeLLM README demonstrates a smaller GGUF path: a Q4_K_M FLUX transformer of approximately 2.60 GB plus a Q5_K_M Qwen3-4B text encoder of approximately 2.89 GB. Those two files total approximately 5.49 GB before tokenizer, scheduler, VAE, configuration, cache and output storage. Only exact selected files may be acquired; downloading the entire 51.8 GB FLUX GGUF or 67.8 GB Qwen GGUF repositories is prohibited.
4. WeeLLM maps `Flux2KleinPipeline` to the same Diffusers pipeline for image-to-image use. Its wrapper filters unsupported call arguments and logs them only at debug level. In the inspected revision, `mask_image` and `strength` can therefore be silently dropped for the ordinary FLUX.2 Klein path. WeeLLM does not map `Flux2KleinInpaintPipeline`, although current Diffusers documents that separate inpaint class.
5. Sprint 5 must wrap WeeLLM behind the existing editor contract, introspect the exact installed signature and reject unsupported arguments before compute. The initial truthful capability is instruction/reference editing with `MaskTransport.NONE`; it is not native-mask inpainting and cannot inherit SDXL's mask capability.
6. WeeLLM invokes Hugging Face download helpers without consistently supplying an explicit project-local destination. Runtime repository IDs are therefore prohibited. A project bootstrap must acquire a pinned allowlist into validated project-local paths, record source revision, size, hash and license, and make normal runtime fully offline.
7. Budget fields are stored on streamer classes, background thread pools use non-waiting shutdown, and no production HTTP service, request scheduler, multi-GPU worker topology or concurrency evidence is included. The safe integration boundary is one transient compute child per device/worker, terminated and reaped after its queue drains. Shared mutable in-process pipelines are not accepted.
8. On one GPU, independent concurrent request execution must be proven rather than inferred. A capacity-one runner is acceptable only as an internal correctness prototype; it cannot be registered as a compliant project service. If compatible batching or safe isolated-worker overlap cannot pass, the FLUX provider remains disabled/unsupported. Request admission without overlapping compute is not concurrency evidence. On multiple GPUs, dynamic request assignment to one isolated worker per selected compatible device is the planned path. A single edit remains intact rather than being split across masks.
9. FLUX.2 preprocessing may resize/crop inputs, so source-canvas preservation and `pixel_exact` cannot be claimed without direct evidence. The raw candidate must be retained and failed preservation must narrow the capability rather than being hidden through source-pixel reinsertion.
10. WeeLLM's package metadata and README badge declare MIT, but the inspected repository has no license text file and GitHub does not detect a repository license. The project may research and run a private evaluation only after recording this ambiguity, but must not vendor or redistribute WeeLLM code or present the integration as release-ready until the maintainer supplies or confirms the applicable license text.
11. Complete Diffusers snapshots and separate Hugging Face/ComfyUI-style safetensors or GGUF components require different loaders. GGUF is loaded at the model/component class, not pipeline level, and every FLUX.2 or Qwen Image family/variant/task combination needs an explicit mapping and capability adapter. See [N011](N011-multi-format-editor-model-loading.md).

## Implementation and live evidence

- The project pins and verifies the exact component allowlist, Q4_K_M transformer and Qwen3-4B Q5_K_M encoder. The authorized Python bootstrap acquired only these artifacts into project-local configured destinations. Offline verification passes. Pinned WeeLLM/gguf dependencies were installed only in the project `.venv`; the missing license text keeps production capability disabled.
- A direct adapter constructs Diffusers `Flux2KleinInpaintPipeline` through the pinned WeeLLM component streamer and calls the native mask/strength signature without WeeLLM's silent keyword filter. A private subprocess harness records raw candidates, empty/full/partial masks, a two-item batch attempt, runtime identity and teardown, but cannot mint service capability.
- The first two Windows/RTX 5070 runs at 256x384 and 128x192 failed: an empty-mask call produced a black candidate after non-finite conversion and a sequential second call failed before denoising. The harness now uses one fresh transient compute child for each compatible group because the pinned WeeLLM text encoder is not safely reusable after eviction.
- Finite-value instrumentation localized later failures to the transformer. Exact metadata comparison then found the root compatibility defect: pinned WeeLLM maps the two BFL `time_in` matrices to FLUX.1 `time_text_embed` names, while Diffusers FLUX.2 requires `time_guidance_embed`. The model and GGUF each cover 169 transformer entries after this exact alias; before the bridge those two parameters stayed on `meta`, explaining arbitrary/non-finite output.
- The adapter now applies only that version-bound alias and fails before compute unless normalized names exactly equal the full Diffusers state dictionary. The final explicit-prompt 512x512 private run completed full, partial, empty and one true two-item batch with coherent images under the 6 GiB total VRAM budget, 1 GiB reserve, 16 GiB process-tree RAM limit and disabled prefetch. It sampled 4,868 MiB peak board use and 15,450,628,096 bytes peak process-tree RSS, reaped every child and returned board use to 0 MiB. A separate private service run admitted two independent callers into one two-item batch and also completed teardown. Empty and partial cases still change unmasked pixels, so `pixel_exact` remains unsupported. Production capability remains disabled by preservation and the missing WeeLLM license text.
- The Gemini transport/accounting repairs also passed live execution: one diagnostic and a two-request concurrent A/B retained three raw candidates with one total attempt per call and closed clients. Changed output geometry and imperfect small badge text leave same-size, text fidelity and `pixel_exact` unqualified.

## Planned decision

Implement WeeLLM/FLUX.2 Klein native-mask editing as a required Sprint 5 workstream behind the existing provider-neutral editor service. Pin the inspected WeeLLM revision or an audited successor; do not depend on an unpinned branch. Because the inspected WeeLLM path does not expose native mask or strength, add an audited project adapter/extension around the exact installed `Flux2KleinInpaintPipeline` capability or another source-verified equivalent. If the pinned dependency cannot expose those semantics without silently dropping controls, Sprint 5 reports the workstream blocked rather than relabeling instruction-only editing as native inpainting.

Use the approved compact GGUF combination as the initial artifact profile. Acquire only the selected Q4_K_M FLUX transformer, Q5_K_M Qwen3-4B text encoder and required small components into the project root. Prove exact dependency compatibility, offline loading, mask polarity, strength semantics, resource limits, lifecycle, concurrency and image quality before advertising the backend.

The editor service exposes an explicit local backend selector with `flux2_klein_native_mask` as the Sprint 5 primary direction and `sdxl_inpainting` as an optional configured backend. A service instance loads only its selected backend so the one-GPU profile never keeps incompatible heavy models resident simultaneously. Use Gemini Flash Lite Image for the bounded cloud editing qualification. No editor is a silent fallback for another; selection follows configuration, capability and policy.

## Validation required before capability

- Inspect and pin the exact WeeLLM dependency graph inside the shared `.venv`; create a separate environment only if a demonstrated ABI/version conflict cannot be reconciled.
- Resolve or explicitly contain the missing repository-license-text risk before any release, vendoring or redistribution.
- Add source-level compatibility tests for the pinned revision, supported kwargs, remote-code prohibition, download denial at runtime and explicit lifecycle close/failure behavior.
- Acquire only an approved manifest into `models/editors/` using the opaque Hugging Face token loader; verify hashes, sizes, license and offline resolution without exposing the token.
- Add native-mask contract tests for white-means-edit polarity, image/mask geometry, empty/full masks, strength bounds, exact unsupported-argument rejection and preservation outside the support region.
- Run bounded Windows/RTX 5070 probes for cold load, one native-mask edit, source size, peak process RAM, board VRAM, disk reads, latency and complete process/GPU teardown.
- Run a two-request test that distinguishes concurrent admission, actual overlapping execution and capacity-one rejection. Do not label queue acceptance as concurrent compute; leave the provider disabled if real non-sequential work cannot be demonstrated.
- Run representative identity, attribute, relation, missing-object/placement, multiple-reference, negation, text/signage, thin-detail, occlusion, protected-region and `pixel_exact`-unsupported cases. Compare raw FLUX, SDXL and Gemini candidates only where their capability contracts overlap.
- Keep Linux CPU contract CI mandatory. Linux/H200, physical multi-GPU and production throughput remain separate live gates.

## Confirmed decisions and implementation gate

1. Confirmed: at most three Flash-Lite planner calls for the entire Sprint 5 evaluation, in addition to five Gemini image-edit calls. Each admitted case receives at most one planner fallback call, with no automatic retries.
2. Confirmed: use the GGUF storage-first FLUX Q4_K_M plus Qwen3-4B Q5_K_M profile, approximately 5.49 GB before the required VAE and small components. Do not download either complete multi-quantization repository.
3. Confirmed: FLUX.2 Klein native-mask editing is the primary local backend direction. SDXL is retained as an optional explicit editor-service configuration.
4. Gate satisfied: the user authorized Sprint 5 implementation. Dependency installation, artifact acquisition, provider calls and GPU execution still require their exact environment, manifest, budget, license and lifecycle checks.

## Index update

The active note register links this note to Sprint 5 provider fallback, Luna evaluation, WeeLLM/FLUX.2 integration, artifact selection, concurrency and editor capability qualification.
