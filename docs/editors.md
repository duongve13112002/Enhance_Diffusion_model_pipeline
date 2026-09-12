# Gemini and Local Editor Adapters

Both providers implement the same application EditRequest concept, not identical vendor arguments or guarantees. Each must have a real request/response implementation. Missing credentials block live testing, not implementation of the adapter contract.

## Gemini

Use the Google GenAI SDK and the currently verified image-editing endpoint. The v0.5 source register described Interactions and the example model ID `gemini-3.1-flash-image`; treat this as an inherited candidate to verify against the user's account, not a permanent default hardcoded in source. [S12][S13][S14] See [sources](sources.md).

Sprint 4 research also identifies configurable `gemini-3.1-flash-lite-image`. Current official documentation says it supports image-plus-text editing and 1K output only, while Flash Image supports additional resolutions. Neither model documents a native hard-mask field. Current pricing lists no free API tier for either image model and lists Lite at a lower 1K output price; verify account availability and current pricing at execution time rather than embedding prices in code. The selected model and a hard call ceiling remain configuration/policy inputs. See [N008](note/N008-sprint4-editor-and-correction-planning.md).

Label SOURCE clearly. Label each reference with identity/design/illustration role, target assignment and do-not-transfer fields. An optional REGION_GUIDE is a separate spatial hint, not an overlay painted into SOURCE and not content to render in the result.

The inherited Gemini documentation describes semantic masking through instructions. An uploaded binary guide is not proof of native hard-mask enforcement. A/B test instruction-only and visual-guide modes. Strict pixel-exact requirements without compositing are unsupported unless actual capability evidence establishes otherwise.

Retain redacted request/response metadata, raw returned image bytes where available, decoded candidate and dimensions. Handle absent images, multiple content blocks, provider blocks and SDK/API incompatibility explicitly. Never substitute the source image as a success result when the provider returns only text.

Cloud permission covers source, references and guides. Running the application locally does not make the Google inference local. Disabling stored conversation state, where supported, does not establish zero service logging or retention. Do not promise data handling beyond verified policy.

An ambiguous timeout may still have consumed provider work/cost. Do not blindly retry editing. Use idempotency/cancellation only if actually supported, and do not silently switch providers.

## Local editor

Provide a separate self-hosted adapter. An OpenAI-shaped `/v1/images/edits` server, such as a tested sd-server preset, is a possible baseline. Verify actual source/reference ordering, mask channel and polarity, response parsing, checkpoint selection and server lifecycle. [S15][S16]

A model alias may identify a server whose checkpoint is fixed at startup; changing the alias may not load a different model. Do not infer a C++ server's behavior from a Diffusers pipeline or vice versa.

| Mode | Payload and meaning |
|---|---|
| `none` | Source plus supported instruction/references; masks are diagnostics only. |
| `visual_hint` | Add a guide as a labeled image when supported; still soft conditioning. |
| `native_mask` | Send the verified field and convention; execution and preservation remain separately tested. |

Do not enable native behavior by guessing that white means edit. Test empty/full masks, alpha/grayscale, resize, source/reference order, no-op, addition and leakage. If the server performs its own paste-back, disclose it and reject that preset when policy forbids it.

A missing server/checkpoint must produce a clear live-test blocker. Do not implement a stub, use Gemini secretly, or return fixtures as a local result. Model files, caches and optional downloads follow [model storage](model-storage.md).

## Candidate integrity

The client must not paste reference assets, reinsert generated crops, copy source pixels onto the candidate, or align/recolor it to conceal preservation errors. Analysis crops and review previews are allowed but are not output editing. Retain the raw candidate for auditing.

If the backend returns a different canvas and same-size is required, preserve the raw output and request review. A configured image-size request is not proof that the backend honored it.

## Deployment and equivalence

The same EditRequest can yield different images and quality between providers, checkpoints, quantizations or runtimes. Gemini acceptance does not certify local acceptance. Repeat task-quality tests when changing a backend. A hosted model has no project-local checkpoint, but all local components retain project-local storage defaults.

Independent jobs may run through a dynamic queue under device/provider capacity limits. Do not retry a paid call merely because its worker lost a connection. Keep local GPU scheduling separate from hosted-service rate limiting. See [GPU execution](gpu-execution.md).
