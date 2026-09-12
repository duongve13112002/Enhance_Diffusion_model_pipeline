# Gemini and Local Editor Adapters

Both providers implement the same immutable `EditRequest`, `EditorResult` and evidence-bound `EditorCapabilities` concepts, not identical vendor arguments or guarantees. The real adapters are implemented; missing credentials or hardware block only their corresponding live qualification. The gateway remains backend-neutral so a future Qwen Image Edit or FLUX.2 adapter can register another implementation without changing orchestration contracts.

## Gemini

The implemented adapter uses `google-genai==2.23.0`, the Interactions API and the user-selected exact model `gemini-3.1-flash-lite-image`. `gemini-3.1-flash-image` is not accepted by configuration and requires separate authorization. The API key is loaded only by project Python through `SecretLoader`; the adapter never logs, exports or persists it.

The request uses ordered inline SOURCE, optional scoped REFERENCE images, optional REGION_GUIDE and one deterministic V06 edit instruction. Output is fixed to 1K JPEG, raw bytes are retained unchanged, and responses containing no image, multiple images, remote-image URIs, wrong media, oversized bytes, incomplete status or provider errors fail explicitly. Each call creates and closes its own SDK client.

Gemini has one concurrency-safe paid logical-call budget with a hard maximum of six reservations and an application no-resubmission policy. A live qualification accepts only a reviewed 2–6-call subset; two independent requests overlap to establish concurrency. Instruction-only and visual-guide A/B evidence is optional, but when supplied it must bind to the same reviewed edit identity. N009 records that the pinned NextGen SDK can translate the prior retry setting into one internal retry, so a repaired transport-attempt gate is required before another live claim. A successful live report, not configuration, upgrades the advertised capacity from one to the observed overlap. Current pricing/availability remain provider facts to verify before each paid run. See [N008](note/N008-sprint4-editor-and-correction-planning.md) and [N009](note/N009-sprint5-recovery-planning.md).

The first Windows live attempt used zero calls because the secret file's inherited ACL failed the project policy. After restricting only that file's ACL without reading its contents, a minimum two-logical-call A/B run reached the provider with 1.797 seconds of request overlap. Both calls failed without image candidates and both clients closed. No further application call occurred, but N009 later showed that the adapter caught the wrong Interactions error family and did not observe SDK-internal retries. This failed report is retained but cannot upgrade capabilities; a future explicitly authorized call requires repaired bounded status classification and transport-attempt evidence without retaining response details.

Label SOURCE clearly. Label each reference with identity/design/illustration role, target assignment and do-not-transfer fields. An optional REGION_GUIDE is a separate spatial hint, not an overlay painted into SOURCE and not content to render in the result.

The inherited Gemini documentation describes semantic masking through instructions. An uploaded binary guide is not proof of native hard-mask enforcement. A/B test instruction-only and visual-guide modes. Strict pixel-exact requirements without compositing are unsupported unless actual capability evidence establishes otherwise.

Retain redacted request/response metadata, raw returned image bytes where available, decoded candidate and dimensions. Handle absent images, multiple content blocks, provider blocks and SDK/API incompatibility explicitly. Never substitute the source image as a success result when the provider returns only text.

Cloud permission covers source, references and guides. Running the application locally does not make the Google inference local. Disabling stored conversation state, where supported, does not establish zero service logging or retention. Do not promise data handling beyond verified policy.

An ambiguous timeout may still have consumed provider work/cost. Do not blindly retry editing. Use idempotency/cancellation only if actually supported, and do not silently switch providers.

## Local editor

The initial managed backend is Diffusers SDXL Inpainting 0.1 at exact revision `115134f363124c53c7d878647567d04daf26e41e`. It uses source-sized RGB plus a source-sized grayscale native mask where white means edit, one coordinated request, the configured inference steps/guidance/strength and a transient child process. It does not accept reference images. The common external-editor client can call any explicitly configured compatible HTTPS service through the same versioned multipart/JSON contract and does not require shared filesystem paths.

The Windows/RTX 5070 qualification verified empty/full/partial masks, source canvas, a direct two-item batch, raw candidate retention and child reaping. A separate service report verified that two independent submissions coalesced into one micro-batch, with invalid-request and deadline failure isolation. Only both exact same-runtime reports advertise native-mask and concurrency capacity two. Visual inspection observed unwanted face changes, so this evidence does not certify product quality or pixel-exact preservation.

| Mode | Payload and meaning |
|---|---|
| `none` | Source plus supported instruction/references; masks are diagnostics only. |
| `visual_hint` | Add a guide as a labeled image when supported; still soft conditioning. |
| `native_mask` | Send the verified field and convention; execution and preservation remain separately tested. |

Do not enable native behavior by guessing that white means edit. Test empty/full masks, alpha/grayscale, resize, source/reference order, no-op, addition and leakage. If the server performs its own paste-back, disclose it and reject that preset when policy forbids it.

A missing server/checkpoint must produce a clear live-test blocker. Pre-live capabilities remain capacity one and do not claim native-mask execution. Do not implement a stub, use Gemini secretly, or return fixtures as a local result. Model files, caches and optional downloads follow [model storage](model-storage.md).

## Candidate integrity

The client must not paste reference assets, reinsert generated crops, copy source pixels onto the candidate, or align/recolor it to conceal preservation errors. Analysis crops and review previews are allowed but are not output editing. Retain the raw candidate for auditing.

If the backend returns a different canvas and same-size is required, preserve the raw output and request review. A configured image-size request is not proof that the backend honored it.

## Deployment and equivalence

The same EditRequest can yield different images and quality between providers, checkpoints, quantizations or runtimes. Gemini acceptance does not certify local acceptance. Repeat task-quality tests when changing a backend. A hosted model has no project-local checkpoint, but all local components retain project-local storage defaults.

Independent jobs run through a bounded dynamic queue under device/provider capacity limits. One constrained GPU uses compatible micro-batches; multiple selected GPUs create one transient worker per device and dynamically distribute independent batches. Configuration fails if a selected GPU would be silently ignored. This is separate from single-request model sharding and from hosted Gemini rate limiting. Do not retry a paid call merely because its worker lost a connection. See [GPU execution](gpu-execution.md).
