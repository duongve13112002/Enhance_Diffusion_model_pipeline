# N008: Sprint 4 Editor and Correction-Slice Planning

Status: proposal awaiting user decisions. Owner: project PM. Created and accessed: 2026-09-12. Supersedes no earlier note.

## Question and purpose

How should Sprint 4 deliver materially more product behavior than a single adapter sprint while keeping editor capability claims, free-tier cloud use, 8 GB development limits, concurrency and resource teardown truthful?

This note supports the Sprint 4 proposal for Gemini editing, one real self-hosted local editor, deterministic and visual verification, final result gating and an executable correction flow from a reviewed `AuditPlan`. It does not approve downloads, cloud calls or a local checkpoint.

## Sources and evidence

- Google's current [Gemini image-generation and editing guide](https://ai.google.dev/gemini-api/docs/image-generation), inspected on 2026-09-12, documents text-and-image editing through the Google GenAI Interactions API and returns image data through the interaction output. This is documentation evidence, not an account or free-tier live test.
- Google's current [Gemini 3.1 Flash Image model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-image) identifies `gemini-3.1-flash-image` as a stable model with image input/output. It does not document a native binary hard-mask field.
- The official [stable-diffusion.cpp server API](https://github.com/leejet/stable-diffusion.cpp/blob/master/examples/server/api.md), inspected on 2026-09-12, documents `POST /v1/images/edits` with multipart prompt, source image, optional mask, output count, size and format fields. A future implementation must pin and inspect an exact commit rather than target moving `master` behavior.
- The official Diffusers [SDXL Inpainting 0.1 model card](https://huggingface.co/diffusers/stable-diffusion-xl-1.0-inpainting-0.1), inspected on 2026-09-12, documents source-image plus binary-mask inpainting through `AutoPipelineForInpainting`, FP16 inference and a 1024-pixel baseline. It also warns that non-masked content can lose sharpness, so native mask transport is not pixel-exact preservation evidence.
- The current Diffusers [Qwen Image pipeline documentation](https://huggingface.co/docs/diffusers/main/api/pipelines/qwenimage) documents semantic editing, multi-image editing and an inpainting pipeline. The official [Qwen-Image-Edit repository](https://huggingface.co/Qwen/Qwen-Image-Edit/tree/main) reports roughly 57.7 GB of source artifacts and a Qwen2.5-VL-7B text encoder, making it a poor first direct-fit assumption for the 8 GB development GPU even though a remote/H200 or quantized service may later be evaluated.
- The stable-diffusion.cpp [memory guide](https://github.com/leejet/stable-diffusion.cpp/blob/master/docs/performance.md) documents CPU/disk parameter placement, explicit VRAM budgets and layer streaming. These are available mechanisms, not evidence that a selected editor checkpoint meets this project's quality, concurrency or latency gates.

No package was installed, no repository was cloned, no model or wheel was downloaded, no secret was read, and no cloud/GPU inference was run for this planning note.

## Findings

1. Gemini is the strongest current candidate for broad semantic edits in the first correction slice, but its documented image-editing interface is instruction/image based. A project-generated region guide remains a soft hint and must never be labeled native hard masking.
2. A local native-mask baseline is valuable even if it covers fewer edit types. SDXL Inpainting 0.1 is the recommended development baseline because it has an official mask-conditioned Diffusers path and is materially smaller than Qwen Image Edit. Its model quality and 8 GB fit still require an exact dependency/artifact check and live measurement.
3. The application contract must describe capabilities instead of pretending the two backends are equivalent. Reference images, native masks, arbitrary canvas sizes, global edits, exact preservation, cancellation and concurrency are separately evidenced fields.
4. `pixel_exact` remains unsupported unless the exact editor runtime proves it without source-pixel paste-back. A native mask does not meet that burden by itself.
5. Sprint 4 can deliver a useful end-to-end slice without solving semantic retrieval or the known Qwen 2-bit requirement-coverage problem. The safe baseline executes edits only from a validated and explicitly reviewed/frozen plan, while Qwen-only plans that lack a trustworthy completeness gate stop at `needs_review`.
6. Multiple requests must be admitted concurrently. Compatible local jobs should form real micro-batches or use parallel device workers; cloud jobs may overlap up to configured provider limits. A proxy that merely queues every eligible request behind one sequential inference loop does not satisfy the project rule.
7. The managed editor should use a transient compute child so idle RAM/VRAM is released after queue drain. External deployments expose lifecycle/capability evidence but remain externally owned.

## Proposed baseline and tradeoffs

- Hosted editor: current `gemini-3.1-flash-image` through the official Google GenAI SDK, with no blind retries, no paid fallback and synthetic/non-private live fixtures only unless the user explicitly supplies another input.
- Managed local editor: `diffusers/stable-diffusion-xl-1.0-inpainting-0.1` through an exact verified Diffusers API in a transient project-owned process. Start with native-mask inpainting and explicitly reject unsupported reference/global/strict-preservation operations.
- External local editor: any explicitly configured HTTPS service implementing the same versioned editor request/result/capability contract. A future Qwen Image Edit, FLUX or stable-diffusion.cpp deployment can plug in without changing orchestration, but it receives no capability flags until tested.
- Verification: deterministic technical checks plus a bounded V06 visual-verification call. Reusing Qwen is advisory rather than independent certification; missing/duplicate requirement results or mandatory uncertainty prevents acceptance.
- Orchestration: one bounded edit round from a reviewed frozen plan, including no-op, unsupported, review, provider failure and successful-candidate paths. This is intentionally broader than editor-only M4 but smaller than full autonomous multi-domain M5.

The main tradeoff is breadth versus autonomy: this proposal makes the real correction path usable and testable now, while leaving fully autonomous requirement completeness and semantic corpus retrieval for a later dedicated sprint instead of concealing the Qwen quality gap.

## User decisions required before implementation

1. Approve or replace the recommended SDXL Inpainting 0.1 managed-local baseline.
2. Authorize or decline the new local model/dependency acquisition and bounded RTX 5070 live run after exact artifact/version review.
3. Authorize or decline at most three free-tier Gemini synthetic-image edit calls, with no paid fallback and no automatic retry.
4. Approve the reviewed-plan execution gate, or explicitly expand Sprint 4 to select and integrate a stronger requirement-planner service.

## Validation still required

- Installed-source verification of the selected Google GenAI, Diffusers, Torch and image APIs in the shared `.venv`; split the environment only on demonstrated conflict.
- CPU contract/adversarial coverage for payload bounds, image roles, native-mask polarity, capability rejection, timeouts, cancellation, concurrency, full verification-ID coverage, artifact ownership and replay invalidation.
- A local live matrix covering empty/full/partial masks, output geometry, leakage outside support, naturalness, source/reference ordering where supported, compatible concurrent work and complete child teardown.
- A bounded Gemini live matrix covering instruction-only versus soft-guide behavior, absent-image/provider-block handling, output geometry, no blind retry and concurrent calls within the free-tier gate.
- Windows/Ubuntu CPU CI. Windows RTX 5070 evidence remains separate from later Linux/H200 live validation.

## Index update

The active note register links this note to editor contracts/adapters, verification, orchestration, configuration and Sprint 4 acceptance evidence.
