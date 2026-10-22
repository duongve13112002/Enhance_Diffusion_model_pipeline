# VLM image transfer limits and the transfer fit (run 439, `req-gen-02` verifier failure)

Task: [R3_GEN_RERUN_439_TASK.md](../../tasks/R3_GEN_RERUN_439_TASK.md) section 8a. Requirements R-261, R-225; decisions 315, 439, 442, 450, 454.

## Why

`req-gen-02` handed the ORIGINAL 4096x2430 reference (1,623,407 JPEG bytes) to the Claude verifier. `claude_client._normalise_image` re-encodes every image as a lossless PNG derivative, which for that photograph is 11,991,054 bytes = 15,988,072 base64 bytes, over the snapshot limit of 10,000,000. The request was refused locally (`ClaudeSetupError`) before credentials, ledger and network, and `_dispatch` reported only `visual_verifier_unavailable`. A pixel cap (16.7 Mpx) admitted the image; a byte cap, which depends on the content, refused it. The fix is a transfer fit at every image-to-VLM boundary (uniform downscale, never crop, never upscale) and a closed refusal code.

## Provider limits (primary sources, read 2026-10-23)

| Provider | Limit | Source (verbatim where quoted) | Repository counterpart |
|---|---|---|---|
| Claude API | "10 MB (base64-encoded) when using the Claude API directly" per image; 5 MB on Bedrock and Google Cloud | [Vision, Request limits](https://platform.claude.com/docs/en/build-with-claude/vision) | `max_base64_image_bytes` 10,000,000 in `configs/providers/claude-capabilities-20261008.json` (artifact-bound: the documented API limit) |
| Claude API | "The maximum dimensions for each image are 8000x8000 px." | same | `max_image_edge` 8000 (artifact-bound) |
| Claude API | More than 20 images in one request: a stricter per-image limit; "resize each image so that neither dimension exceeds 2000 px" | same | `many_images_threshold` 20, `many_images_max_edge` 2000 (artifact-bound) |
| Claude API | Request size 32 MB for standard endpoints | same, linking the API overview | `max_request_bytes` of the snapshot (artifact-bound) |
| Claude API | The API downscales above the model's native resolution: long edge 2,576 px / 4,784 visual tokens for Claude 4.7 and later, 1,568 px / 1,568 tokens for other models; aspect ratio preserved; token cost `ceil(w/28) * ceil(h/28)` | same, "Resolution and token cost" | `image_upper` in `ClaudeStageClient.prepare` uses the same formula. A transfer above the native edge is never sharper to the model; it only costs request bytes. |
| Claude API | "Claude does not parse or receive any metadata from images"; JPEG, PNG, GIF, WebP | same, FAQ | The PNG derivative drops EXIF after applying the orientation (`exif-srgb-png-v1`). |
| Gemini Developer API | "Inline image data limits your total request size (text prompts, system instructions, and inline bytes) to 20MB." No numeric File API threshold; 3,600 images per request; PNG, JPEG, WEBP, HEIC, HEIF; images over 384 px are tiled in 768x768 tiles of 258 tokens | [Image understanding](https://ai.google.dev/gemini-api/docs/image-understanding) | `GEMINI_INLINE_REQUEST_BYTE_LIMIT` 20 MiB (`config.py:5003`, artifact-bound) |
| Local OpenAI-compatible VLM (llama.cpp, vLLM, SGLang) | No provider-wide image byte limit. The bounds are the deployment's: the listener `max_request_bytes`, the model's image-token budget (`vision.image_min_tokens` / `image_max_tokens`) and the profile's `max_image_bytes` / `max_total_image_bytes`, which bound the fitted wire bytes (never the original) | Repository code and [N012](N012-resource-envelope-and-openai-compatible-services.md), [N030](N030-openai-compatible-runtime-protocols.md) | deployment choice, therefore a profile value |

Open points: the Claude pages show their date only through the model names (Opus 5.5, Haiku 5.5), not a "last updated" stamp; Gemini counts the whole request, not one image, against 20 MB. Neither provider documents how its own resizer filters; nothing here claims the verdict quality after our Lanczos downscale (that is measured, not assumed).

## Classification of the existing 10,000,000 limit

`max_base64_image_bytes` stays: it is the documented API limit copied into a hash-pinned capability snapshot, so it is `artifact-bound`, not a deployment choice. It is no longer the only gate, because it refused an image the profile had admitted. The profile now states the transfer bound the client works to (`image_transfer.max_transfer_bytes`); the client refuses a profile whose bound exceeds the artifact limit (`4 * ceil(bytes / 3) > max_base64_image_bytes`), so the user's value can be lower than the API limit but never silently higher.

## Design

| Piece | Rule |
|---|---|
| Fit | One provider-neutral function (`image_transfer.py`): keep the image if it fits the profile's byte bound and edge bound; otherwise scale uniformly with Lanczos to the largest long edge that fits, recomputed from the achieved size, never upscaling, never cropping. The short side is rounded to the nearest pixel; the relative aspect error must stay within `max_aspect_error` or that edge is skipped. |
| Original size | No check on the ORIGINAL byte count precedes the fit (it refused fittable images, e.g. a 19 MB lossless 6 Mpx PNG). Only the fitted bytes are bounded (`max_transfer_bytes` per image, `max_total_image_bytes` for the set) plus a memory guard on disk reads (`MAX_SOURCE_READ_BYTES`, 128 MiB, safety-bound). |
| Sample range | `I;16*` is rescaled linearly by its nominal range 0..65535 to 0..255 (never clipped); `I` and `F` have no nominal range and are refused (`image_transfer_unsupported_mode`). Alpha is kept on a re-encode. |
| Orientation | The original is recorded in the oriented (displayed) frame by the one `ImageTransferRecord.of`, on both routes; the Claude receipt keeps the stored size apart (`encoded_width/height`). |
| Several frames | An image with several frames that would be re-encoded is refused (`image_transfer_multiframe`), never cut to the first frame. In-bound bytes pass through unchanged. No profile value allows first-frame use: cutting frames is a fidelity change, not a deployment choice. |
| Bomb header | A header that declares more pixels than Pillow decodes (`DecompressionBombError`) is refused before decode (`image_transfer_oversized`), never passed with a 0x0 record. |
| Set | A set over `max_total_image_bytes` is fitted jointly: every image above an equal share of the room is refitted to the share (none dropped); if no share fits: `image_transfer_total_unfittable`. |
| Refusal | If no edge at or above `min_edge_px` fits, the image is refused with the closed code `image_transfer_unfittable`; the reference is never dropped and the request is never sent. A transfer refusal is an input property: it maps to `visual_image_transfer_refused`, which is outside the escalation allowlist, so it never triggers a paid Claude escalation. |
| Record | Per image: original bytes, size and sha256; transfer bytes, size and sha256; scale. Per Claude call: the same list in the receipt `images` (already persisted by the evidence writer) and, with the same fields, in the job record (`record.verifier.image_transfers`). Per job: a refused call is a closed `failures[]` entry in `record.verifier`. |
| Claude | `ClaudeStageClient.prepare` is the one choke point of every Claude image: verification, identity judgments, count route, escalation, merged call and planner calls all go through `_normalise_image`, so the fit applies to all of them by construction. |
| Local | The OpenAI-compatible client (`qwen_client.py`) calls the same function with `vision.image_transfer` on its three wire paths; guarded reference bytes are not re-encoded, but are recorded with their stored size and refused as unfittable if over the transfer bound; per-call records are on `OwnedRawResponse.image_transfers` and are copied into the generation job record (`record.verifier.image_transfers`: visual verification, identity judging) and the reference-verification evidence. Generation planning sends no image; the correction-flow planner is not yet recorded. |
| Gemini | Not wired (residual, vlmn R3): the Flash-Lite requirement planner (`gemini_flash_lite_planner.py:232`, `source.data` sent unfitted and unrecorded), the Gemini editor and the diagnostic. The diagnostic (`vlm_diagnostic.py`) is evaluation-only, sends identical images to every arm and keeps its own closed refusal at the 20 MiB inline limit (PM review pending). The OCR VLM reader sends its own prepared PNG under OCR bounds. |

## Verification status

Documentation read on 2026-10-23 (WebFetch of the two pages); repository claims checked in code. The offline reproduction is `runs/r3-gpu4/20261022-w439/evidence/diag-verifier-repro/`. Unit, property and site-sweep tests (all CPU, labelled doubles) are listed in the task file, sections 10b and 10d (fix round 1, after two NOT READY reviews). Observation: Pillow's TIFF plugin reports an already-oriented size, so the tag-derived oriented size would double-swap for TIFF; TIFF is not an admitted media type (PNG, JPEG, WebP), and the property test uses only admitted types. No live call, no GPU. Not independently reviewed after fix round 1.
