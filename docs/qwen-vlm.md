# Local Qwen Vision Controller

The selected base model is Qwen3.5-2B, served from the non-MTP Unsloth `UD-Q2_K_XL` GGUF with the same-revision F16 multimodal projector. The immutable revision, filenames, sizes and SHA-256 values are enforced by the artifact manifest; no `-VL` or `-Instruct` suffix is invented. The GGUF is a third-party conversion of the Qwen model, not a Qwen-published binary. [S07][S08] See [N006](note/N006-qwen35-2b-gguf-service-planning.md).

The tested Windows runtime is official llama.cpp release `b10883`, commit `91f6a6cf361385700bbe15981f0f39909df77498`, from a hash-pinned CUDA 13.3 release bundle. Linux uses a project-local source build from the same tag/commit because the official release does not publish an equivalent Linux CUDA archive. Linux/H200 execution is not yet live-tested.

## Transport

Use the pinned official `openai==3.13.0` client with an explicit self-hosted `base_url`, model alias, timeout and JSON-schema response format. The SDK is transport, not a cloud requirement. Managed-local mode is numeric loopback. External mode accepts an explicit HTTPS service on another backend and loads only its configured project-local credential; a missing endpoint cannot fall back to the public OpenAI service. [S09][S10][S11]

The server must actually receive image data through the correct projector/template. Smoke-test the same question on images with different visual content. Valid JSON alone does not demonstrate working vision.

The managed profile explicitly selects `vision.thinking` and `vision.reasoning_budget_tokens`. The tested R1 choice remains `false`/`0`, forwarded to the pinned server as `--reasoning off --reasoning-budget 0`; `/think` and `/nothink` are not used. A separate enabled-thinking profile must supply a positive budget below its output cap and pass the per-slot context guard. Pinned server source forwards the startup reasoning switch to the GGUF template's `enable_thinking` variable; this is wire evidence, not a successful enabled-thinking GPU qualification. The selected template has no named `reasoning_effort` variable, so named effort tiers are not exposed. External service profiles set thinking and budget to `null`: this client neither controls nor claims the remote service's reasoning behavior. Images are placed before the final task text in the OpenAI content array. On the RTX 5070, leaving reasoning/template behavior at `auto` reproduced a CUDA synchronization failure when the fully offloaded model and GPU projector processed an image. Full model/projector GPU execution passed after reasoning was disabled. The failure pattern is consistent with open llama.cpp reports involving Qwen3.5 M-RoPE image positions; it is not evidence that every such crash has the same root cause.

`vision.structured_output` is an explicit wire selector: `json_schema` sends the application-supplied JSON Schema; `json_object` sends only a JSON-object response constraint, with no fallback between them. The application still validates every response locally and fails closed. The former `capability_checked` profile value was unused and is no longer accepted. Sending a schema or `strict: true` in its OpenAI wrapper is not proof that the pinned llama.cpp grammar enforces local model-validator rules; the C06 `incomplete_without_reason` result was a local cross-field rejection absent from the transmitted schema. See [the wire parity audit](../tasks/R1_QWEN_SCHEMA_WIRE_READONLY_AUDIT.md).

Request sampling is profile-level: `vision.sampling_temperature`, `sampling_top_p` and `sampling_presence_penalty` use standard Chat Completions fields on both transports. Managed llama.cpp additionally receives `sampling_top_k` and `sampling_min_p` through its documented request extension fields; external profiles must set those two to `null` because endpoint support is unqualified. The explicit R1 values preserve the observed pinned-server baseline: temperature `0.0`, top-p `0.95`, top-k `40`, min-p `0.05`, presence penalty `0.0`. These are not Qwen model-card recommendations. Per-request inference overrides are not implemented. Tests prove configuration and exact SDK arguments, not effective remote sampling or output quality. See [N024](note/N024-qwen-vlm-inference-config-boundary.md).

An active configured-Qwen planner or correction runtime requires a complete `vision` profile even when settings are constructed directly in Python. Configurations without Qwen may omit `vision`, which then remains `null`; Qwen service/client entry points fail clearly if called on one. All vision fields are explicit, including the unchanged managed replica-failure cooldown, so direct construction cannot silently choose a model, path or device.

## Stage boundaries

Audit receives the original prompt, source, selected candidate data and a read-only policy summary. Use [the prompt registry](../prompts/README.md). Each call gets one stage's template, minimal schema and relevant images; never send this entire repository to a 2B model.

The optional enhanced prompt is serialized as explicitly non-authoritative context and cannot be used as a requirement source. Arbitrary upstream metadata, internal URLs and registry-private fields are not forwarded to the VLM; only the application-owned source ID, hash and dimensions are sent. Every reference image requires an explicit requirement-scope entry. An empty scope is context-only and cannot be cited by an edit; an absent scope is rejected rather than treated as permission.

Keep concise evidence rather than long narration. Bound output tokens, timeouts, extra calls and any watchdog. The managed profile rejects `max_output_tokens + image_max_tokens >= context_size // server_parallel_slots`; this reserves at least one output slot after a maximum-token image, but does not calculate all request text, schema and multiple-image tokens. Dynamic request admission remains necessary for a complete capacity guarantee. Detect truncation; never repair it by dropping requirements or checks. A schema-repair call fixes only unambiguous structural errors and shares the optional-call budget.

Query refinement, instance selection and placement refinement are optional, not an unlimited agent loop. The editor instruction is compiled deterministically from validated data; a separate prompt-writing model is not mandatory.

## Reliability

Self-reported confidence is not a calibrated probability. Preserve ambiguous, occluded, absent and too-small states. Test no-op and false-positive cases as well as successful edits. The same local VLM may audit and verify to save resources, but this is not independent corroboration.

For verification, send the frozen requirement ledger, before/after images and applicable references, not a claim that the editor succeeded. Human-reviewed task tests remain necessary for precision and semantic quality.

## Storage and placement

Model, projector and caches follow [project model storage](model-storage.md). CPU placement is a development option if RAM permits; GPU placement requires explicit resource ownership. Do not keep Qwen, SAM and the local editor resident together on 8GB by default. A client-side semaphore does not unload a separate server process. See [development resources](dev-8gb.md).

The tested Windows profile offloads all 25 model layers and the projector to `CUDA0`, uses exactly 1,024 image tokens, two parallel slots and no warm pool. The final two-image smoke observed about 2,328 MiB board VRAM and about 1.81 GB process working set at sampled peaks. Teardown returned observed board VRAM to 0 MiB and left no owned `llama-server` process. These are bounded smoke measurements, not production capacity or a Linux/H200 estimate.

Managed multi-GPU configuration supports two distinct modes. `replicated` starts one exact server per selected GPU on deterministic loopback ports and leases the least-active healthy replica for independent requests. `sharded` starts one llama.cpp server with explicitly validated row/tensor/layer split arguments when the selected backend supports that topology. Replica start failure is isolated with a bounded cooldown; the same request is not retried on another replica after an unknown completion. Every selected device must match the application GPU list.

## Quality boundary discovered in Sprint 2

The 2B 2-bit model passed image dependence and a minimal no-op, but failed the extended production-planner gate. It omitted a negative requirement, collapsed several visual obligations into one entity requirement, emitted unjustified full-frame entity boxes and looped to truncation while dismissing an absent requested object. The client and validator rejected malformed/truncated cases and always cleaned up, but cannot detect a requirement that was never emitted without a trusted ledger.

Do not use this model as the sole authority for requirement extraction in production. The recommended next evaluation is either a frozen requirement ledger supplied by a separately evaluated text-understanding/upstream stage, with Qwen restricted to per-requirement visual observation, or a higher 2B quantization measured against the same fixed cases. Both are proposals pending user approval; the implementation must not substitute a model or add calls silently.

Sprint 4 exercised the fixed C01-C14 multilingual/caption-format matrix with one managed Qwen generation and at most two concurrent requests. All fourteen cases received one attempt; nine plans were structurally valid and five failed through truncation or strict response validation. None covered the complete trusted semantic ledger and only C08 selected the safe expected route. The server stopped after the final lease and observed board use returned to zero. These results reinforce the planner limit; they do not invalidate Qwen as a bounded image observer.

Sprint 5 now places a source-bound trusted ledger before the audit. Structured tags/JSON/XML may be extracted mechanically; natural language uses Qwen first, at most one bounded repair/re-evaluation, then one explicitly enabled and budgeted Gemini Flash-Lite planner call. The Qwen audit must bind every immutable requirement ID exactly once, and deterministic reconciliation owns the edit/no-op decision.

The first live structured-ledger audit still failed safely: for a source with a dark police cap and the requirement `bright red cap`, Qwen called the requirement satisfied while its own coverage note described the mismatch, repeated that note until the JSON was truncated, and produced no review bundle. The owned server stopped and board VRAM returned to 0 MiB. Qwen therefore remains first, but this 2B 2-bit build is not qualified as a sole semantic audit authority.
