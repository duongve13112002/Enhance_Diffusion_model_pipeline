> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Attack Catalogue: R3-OCR-READERS (Decision 130)

This pre-mortem catalogue establishes the hostile input space, concurrency races, protocol disruptions, and failure modes for the planned `ocr-v1` microservice before any implementation code is written. It builds on the approved Step 0 plan in [R3_OCR_READERS_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ocr-pm-g/notes/R3_OCR_READERS_TASK.md) and reuses patterns from [editor_worker_protocol.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ocr-pm-g/src/image_correction/editor_worker_protocol.py), [gpu_lease.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ocr-pm-g/src/image_correction/gpu_lease.py), [dino_backend.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ocr-pm-g/src/image_correction/dino_backend.py), [resource_envelope.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ocr-pm-g/src/image_correction/resource_envelope.py), and [sam3_process_ownership.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ocr-pm-g/src/image_correction/sam3_process_ownership.py).

---

## Recommended Fail-Closed Allowlist Invariant

> **The Fail-Closed Allowlist Invariant for R3-OCR-READERS:**
> 1. **Intake Invariant:** Every incoming request must match an explicit, schema-validated allowlist (permitted media types `image/png`, `image/jpeg`, `image/webp`; strictly positive image dimensions below `max_image_pixels`; body bytes below `max_request_bytes`; JSON recursion depth bounded by `MAX_STORED_JSON_DEPTH`). Any unsupported modality, unknown field (`extra="forbid"`), or out-of-range option is refused with HTTP 400 (`invalid_request` or `image_invalid`) before any worker scheduling occurs.
> 2. **Execution & Topology Invariant:** A local reader worker is never launched without verified local weight hashes, manifest containment under `models/ocr`, verified Python venv paths, an exclusive host-local GPU lease (`GpuLeaseManager`), and a clean CUDA environment (`CUDA_DEVICE_ORDER=PCI_BUS_ID` with zero ambient `CUDA_VISIBLE_DEVICES`). VLM reader requests run strictly client-mode with no GPU claim. If any check fails, execution halts immediately with `setup_refused` or `gpu_lease_conflict` (HTTP 503).
> 3. **Semantic Integrity Invariant (Absence is not Success):** A parse error, decode truncation, malformed JSON, out-of-bounds coordinate, or unhandled exception must **never** resolve to an empty line list (`{text: "", lines: []}`) or a partial success. Incomplete spotting lines must be dropped with `truncated: true`, and malformed VLM outputs must fail closed with an explicit error. Unverifiable output is never certified evidence of absence for leak detection or text validation.

---

## Class 1: Unicode and Spelling

### 1.1 Vietnamese Diacritics NFC / NFD Permutation
- **Attack Input / Event:** An image containing Vietnamese text with tones (e.g., `"Tiếng Việt"`, `"Đường Phở"`) where one backend emits precomposed NFC (`\u1EBF`, `\u0111`) while another (or downstream ground truth) uses decomposed NFD (`e` + `\u0302` + `\u0301`). Alternatively, an attacker intentionally crafts prompts with combining sequences to test bypass.
- **Wrong Outcome:** Downstream watermark/leak detection (R-261 T7) performs exact substring matching or regex search using NFC; NFD output silently evades the check, allowing reference text to leak. Conversely, if the service mutates raw text via silent normalisation, it violates Section 10 ("no Unicode normalisation in the service") and corrupts test fixtures.
- **Test:** `test_unicode_vietnamese_raw_preserved_verbatim_with_nfc_nfd_distinct_views`

### 1.2 Combining Mark Stacking and Zalgo Flooding
- **Attack Input / Event:** An image containing adversarial glyphs with 50+ stacked combining diacritics (`U+0300` to `U+036F`) on a single base character.
- **Wrong Outcome:** Downstream regex evaluators enter catastrophic backtracking; token slicing splits UTF-8 code points mid-sequence, leading to corrupted surrogate strings or serialization failures in JSON encoding over stdin/stdout.
- **Test:** `test_unicode_stacked_combining_marks_bounded_and_valid_utf8`

### 1.3 CJK and Full-Width Latin Confusion
- **Attack Input / Event:** An image with Latin/Vietnamese text processed by PaddleOCR-VL, which hallucinates Chinese ideographs (a known A0 failure mode), or an image containing full-width ASCII (`\uFF01`–`\uFF5E`) and CJK ideographic space (`\u3000`).
- **Wrong Outcome:** Keyword-based filtering misses text because ASCII `"SALE"` was decoded as full-width `"ＳＡＬＥ"`; CJK hallucinations pollute the prompt ledger and cause false requirement failures.
- **Test:** `test_unicode_cjk_fullwidth_character_handling_and_hallucination_isolation`

### 1.4 BiDi Overrides and Directional Spoofing
- **Attack Input / Event:** Text containing Right-to-Left (RTL) Arabic/Hebrew phrases interspersed with Left-to-Right (LTR) numbers or explicit BiDi controls (`U+202E` RLO, `U+200E` LRM).
- **Wrong Outcome:** Line ordering and coordinate bounding boxes invert reading order; log files in administrative consoles are visually spoofed by bidirectional override characters hiding malicious leak text.
- **Test:** `test_unicode_bidi_controls_reading_order_and_log_sanitization`

### 1.5 Zero-Width Characters and Confusable Separators
- **Attack Input / Event:** Text rendered with embedded Zero-Width Space (`U+200B`), Zero-Width Non-Joiner (`U+200C`), or Byte Order Marks (`U+FEFF`) between characters (e.g., `S·E·C·R·E·T`).
- **Wrong Outcome:** Human-visible text matches a forbidden watermark, but string comparison in `plain_text` or verifier logic fails to detect the leak because invisible codepoints break substring equality.
- **Test:** `test_unicode_zero_width_characters_retained_in_raw_and_stripped_in_plain`

### 1.6 Surya Raw Markup Pollution vs Plain Text
- **Attack Input / Event:** Surya returns bounding-box text containing formatting tokens and HTML-like tags (e.g., `<b>Header</b>`, `[MATH] x < y [/MATH]`, or raw XML entities `&amp;`).
- **Wrong Outcome:** Naive consumers treat `text` as raw text and suffer markup injection; naive stripping of `<...>` deletes legitimate mathematical formulas (e.g., `x < y`) in `plain_text`.
- **Test:** `test_unicode_surya_markup_plain_text_derivation_without_math_loss`

---

## Class 2: Negation and Quantity

### 2.1 Degenerate Empty / Single-Pixel Images
- **Attack Input / Event:** Caller submits a 0x0 image (caught at boundary) or a 1x1 solid-color / transparent PNG.
- **Wrong Outcome:** Division-by-zero in patch calculation (`max_pixels // patch_size`), aspect ratio calculation crashes the vision transformer backbone, or convolution asserts failure, causing an unhandled 500 error instead of a clean empty line result.
- **Test:** `test_quantity_single_pixel_image_returns_clean_empty_lines`

### 2.2 Zero Lines Detected (Visual Silence)
- **Attack Input / Event:** A high-resolution landscape photo with zero text passed to PaddleOCR-VL (`Spotting:`) or Surya.
- **Wrong Outcome:** PaddleOCR-VL loops or hallucinates repetitive tokens until token cap; Surya empty polygon array causes index errors (`IndexError: list index out of range`) in crop batching; response schema emits `null` instead of empty list `[]`.
- **Test:** `test_quantity_zero_text_image_returns_empty_lines_without_hallucination`

### 2.3 Microscopic Text Bomb (Thousands of Lines)
- **Attack Input / Event:** Synthetic image rendering 4,000 dense lines of tiny text.
- **Wrong Outcome:** Surya creates 4,000 image crops; chunked recognition batches overwhelm worker VRAM; stdout frame size exceeds `MAX_FRAME_BYTES` (512 MB), triggering a protocol violation; request deadline fires mid-batch.
- **Test:** `test_quantity_thousands_of_lines_bounded_by_line_cap_and_frame_limit`

### 2.4 Degenerate, Inverted, and Out-of-Canvas Bounding Boxes
- **Attack Input / Event:** Worker generates inverted boxes (`x2 < x1`, `y2 < y1`), negative coordinates (`x1 = -10`), coordinates exceeding image canvas (`x2 > orig_width`), or zero-area lines (`x1 == x2`, `y1 == y2`).
- **Wrong Outcome:** SAM mask generation fails with OpenCV polygon assertion; negative array slices in downstream crop logic extract incorrect bounding boxes or crash with memory errors.
- **Test:** `test_quantity_box_coordinate_clamping_and_zero_area_rejection`

---

## Class 3: Identity and Binding

### 3.1 Coordinate Frame Inversion Across Rescaling Stages
- **Attack Input / Event:** Caller sends a 3000x2000 image. Front applies shrink-only long-side cap to 1536 (scale = 0.512). PaddleOCR-VL Spotting applies 2x Lanczos upscale (since both sides < 1500? No, 1536 is >= 1500, but if image was 1200x800, cap keeps 1200x800, then Spotting upscales 2x to 2400x1600). Processor then scales to `max_pixels`. Model outputs location tokens `<|LOC_0|>` to `<|LOC_1000|>`.
- **Wrong Outcome:** Inversion logic assumes `LOC_n / 1000 * orig_dim` directly, ignoring intermediate aspect padding, or applies the 2x upscale factor twice. Coordinates are offset by 200–500 pixels, producing inpainting masks that erase pristine scene regions while leaving text intact.
- **Test:** `test_identity_coordinate_frame_mapping_inverts_cap_and_upscale_exactly`

### 3.2 Quad Polygon Vertex Permutation (Bowtie Polygons)
- **Attack Input / Event:** Model outputs 4 points for a box, but vertex ordering is arbitrary or permuted (e.g., Top-Left, Bottom-Right, Top-Right, Bottom-Left).
- **Wrong Outcome:** Connecting vertices in sequence yields a self-intersecting "hourglass/bowtie" polygon. Polygon rasterization produces near-zero area or invalid raster masks in downstream SAM segmentation.
- **Test:** `test_identity_polygon_vertices_normalized_to_clockwise_convex_quad`

### 3.3 Location Token Grammar and Out-of-Bounds Tokens
- **Attack Input / Event:** PaddleOCR-VL emits invalid location token sequences: `<|LOC_1005|>`, incomplete coordinates (7 location tokens instead of 8), or non-location text interspersed inside a coordinate block.
- **Wrong Outcome:** Regex parser extracts partial coordinates, shifts coordinate assignment (treating X as Y), or maps box outside `[0, 1000]`.
- **Test:** `test_identity_spotting_loc_tokens_strictly_bounded_and_eight_tuples_enforced`

### 3.4 Micro-Batch Cross-Talk and Request-Result Swapping
- **Attack Input / Event:** Front coalesces Request A (user 1) and Request B (user 2) into one micro-batch. Worker internally sorts batch items by aspect ratio or patch count to optimize transformer throughput.
- **Wrong Outcome:** Results array returned by worker matches internal execution order rather than incoming index order. User 1 receives User 2's OCR text, causing private image data leakage across requests.
- **Test:** `test_identity_micro_batch_strict_item_identity_and_ordering_retention`

### 3.5 Backend Identity and Capability Mismatch
- **Attack Input / Event:** Profile is configured for `reader: surya`, but worker spawned is PaddleOCR-VL, or task is configured as `ocr` (no boxes) when caller requested boxes.
- **Wrong Outcome:** Service returns null boxes without reporting the capability deficiency, or uses incompatible output parsers, leading to unhandled parser exceptions.
- **Test:** `test_identity_handshake_verifies_reader_kind_revision_and_capabilities`

---

## Class 4: Concurrency and Lifecycle

### 4.1 Process Kill Mid-Weight-Load Leaving GPU Lease Stranded
- **Attack Input / Event:** Supervisor acquires host-local GPU lease (`GpuLeaseManager.acquire`). Worker process is spawned and begins PyTorch CUDA initialization. While holding the lease, the worker is killed (SIGKILL or host OOM killer).
- **Wrong Outcome:** Supervisor fails to catch the abrupt worker termination; the GPU lock file remains locked in `.tmp/`, causing all subsequent service starts to fail with `GpuLeaseStrandedError` until manual file deletion.
- **Test:** `test_lifecycle_worker_crash_during_startup_releases_gpu_lease`

### 4.2 Queue Drain Teardown vs Concurrent Request Arrival Race
- **Attack Input / Event:** Queue depth reaches 0. Supervisor initiates worker shutdown sequence (`close` frame sent, lease release scheduled). Exactly during this teardown window, a new HTTP request arrives at `/v1/ocr/lines`.
- **Wrong Outcome:** Request is routed to a terminating worker pipe (raising broken pipe error `EditorWorkerProtocolError`), or worker teardown hangs indefinitely waiting for the new request.
- **Test:** `test_lifecycle_drain_stop_race_with_incoming_request_rejects_or_restarts_cleanly`

### 4.3 Request Deadline Expiry During Multi-Image Batch Execution
- **Attack Input / Event:** A micro-batch of 4 heavy images is running on GPU. Request timeout (e.g. 5.0 s) fires after 5.01 s before completion.
- **Wrong Outcome:** Supervisor abandons the asyncio task but leaves worker running on GPU; or supervisor closes pipe while worker writes result, leaving GPU VRAM unreleased and subsequent requests blocked.
- **Test:** `test_lifecycle_batch_deadline_kills_worker_process_and_frees_gpu_memory`

### 4.4 Dual Heavy Service Collision on Single 8 GB GPU
- **Attack Input / Event:** OCR service configured for CUDA GPU 0 starts while DINO (or SDXL) service is active on GPU 0.
- **Wrong Outcome:** Both services allocate memory simultaneously, exceeding the 8 GB laptop VRAM and causing CUDA OOM or driver crash. Supervisor must fail fast with `503 Service Unavailable` (`gpu_lease_conflict`).
- **Test:** `test_concurrency_dual_service_lease_conflict_returns_503_without_cuda_init`

### 4.5 Windows Zombie Process Tree on Worker Termination
- **Attack Input / Event:** On Windows, supervisor calls `process.terminate()` or `os.kill(pid, SIGTERM)`. The worker was launched via a venv wrapper or spawned OpenMP/MKL worker threads.
- **Wrong Outcome:** The parent `python.exe` exits, but child processes or worker threads remain running as background zombies, holding VRAM allocations and file locks on model weights.
- **Test:** `test_lifecycle_windows_job_object_ensures_zero_orphaned_descendant_processes`

### 4.6 Ambient `CUDA_VISIBLE_DEVICES` Index Desynchronization
- **Attack Input / Event:** Environment contains ambient `CUDA_VISIBLE_DEVICES=1`, while config specifies `gpu_ids: [0]`.
- **Wrong Outcome:** Supervisor locks physical GPU 0 via `gpu_lease.py`, but PyTorch maps logical device 0 to physical GPU 1, causing silent collision with another service running on GPU 1.
- **Test:** `test_concurrency_ambient_cuda_visible_devices_rejected_by_managed_environment`

---

## Class 5: Protocol and Platform

### 5.1 Giant Frame Size Header Injection
- **Attack Input / Event:** Malicious or corrupted worker stream emits a 4-byte frame header declaring length `0xFFFFFFFF` (4 GB) or exceeding `MAX_FRAME_BYTES` (512 MB).
- **Wrong Outcome:** Supervisor calls `stream.read(size)` or allocates a multi-gigabyte bytearray, causing host memory exhaustion and crashing the FastAPI server.
- **Test:** `test_protocol_frame_header_exceeding_max_limit_rejected_before_read`

### 5.2 Truncated Frames and Mid-Stream EOF
- **Attack Input / Event:** Frame header declares 4,096 bytes, but the stream closes abruptly after 1,024 bytes.
- **Wrong Outcome:** Supervisor hangs indefinitely in a blocking read, or raises an unhandled generic `struct.error` instead of raising a structured `WorkerProtocolError`.
- **Test:** `test_protocol_partial_frame_eof_raises_structured_protocol_error`

### 5.3 Stdout Desynchronization via Library Logging / Warnings
- **Attack Input / Event:** Third-party libraries (Transformers, Surya, PyTorch, C++ CUDA runtime) write unformatted warnings, banners, or progress bars directly to raw `sys.stdout`.
- **Wrong Outcome:** Unframed text characters are read as the 4-byte big-endian frame length. ASCII `"Warn"` (`0x5761726E` = 1.46 GB) desynchronizes the framing parser, causing permanent protocol failure.
- **Test:** `test_protocol_stdout_pollution_isolation_via_fd_redirection`

### 5.4 Cross-Platform Signal and Path Handling (Windows vs Linux)
- **Attack Input / Event:** Worker cleanup paths assume POSIX `SIGKILL` / `SIGTERM` or forward slashes in relative paths; cache paths use Windows drive letters (`D:\...`) or UNC paths.
- **Wrong Outcome:** Cleanup code raises `AttributeError: module 'signal' has no attribute 'SIGKILL'` on Windows; path validation rejects legal Windows paths or permits directory traversal via backslash normalization flaws.
- **Test:** `test_platform_path_containment_and_process_signals_cross_platform`

### 5.5 Image Decompression Bomb Attack
- **Attack Input / Event:** An attacker posts an image with a compressed size of 200 KB that expands to 100,000 x 100,000 pixels (30 GB uncompressed bitmap in RAM).
- **Wrong Outcome:** Front decodes image without PIL `MAX_IMAGE_PIXELS` bound, leading to host memory exhaustion and process termination.
- **Test:** `test_platform_decompression_bomb_rejected_at_boundary_with_413`

### 5.6 EXIF Orientation Mismatch in Box Mapping
- **Attack Input / Event:** Input JPEG has EXIF orientation tag 6 (90° clockwise rotation).
- **Wrong Outcome:** Bounding boxes are computed against the transposed image but returned to caller without rotation adjustment, or vice versa, causing a 90° rotation error in all detected boxes.
- **Test:** `test_platform_exif_orientation_normalized_consistently_with_box_coordinates`

### 5.7 CMYK, Palette, and Alpha Channel Tensor Conversion
- **Attack Input / Event:** Input image is formatted as CMYK, 1-bit palette (`P`), 16-bit grayscale (`I;16`), or RGBA with transparent background.
- **Wrong Outcome:** Conversion to PyTorch tensor fails with shape mismatch (4 channels instead of 3), or CMYK inversion renders text unreadable, causing false zero-detection.
- **Test:** `test_platform_non_rgb_image_modes_converted_to_rgb_without_distortion`

### 5.8 Corrupt and Animated WebP / GIF Intakes
- **Attack Input / Event:** A multi-frame animated GIF/WebP, or a truncated/malformed WebP payload (revisiting the A0 WebP 400 defect).
- **Wrong Outcome:** Vision processor iterates through all frames causing request timeout, or worker crashes with unhandled C-level decode exception.
- **Test:** `test_platform_animated_or_malformed_webp_fails_cleanly_with_image_invalid`

---

## Class 6: Failures

### 6.1 Silent S3 Network Download in Surya
- **Attack Input / Event:** A missing weight file or altered `manifest.json` triggers Surya's `surya.common.s3.download_directory`, which issues outbound HTTP requests via `requests.get` to `https://models.datalab.to`, ignoring `HF_HUB_OFFLINE=1`.
- **Wrong Outcome:** Service violates the strict offline sandbox rule, stalls for network timeouts when offline, or pulls untracked artifacts.
- **Test:** `test_failures_surya_offline_blocks_s3_requests_via_unroutable_env`

### 6.2 Hugging Face Hub Offline Gaps in PaddleOCR-VL
- **Attack Input / Event:** `AutoProcessor.from_pretrained` or `AutoModel.from_pretrained` executed without `local_files_only=True`, while network is intermittently available.
- **Wrong Outcome:** Library attempts to query remote Hugging Face API for newer commits, violating reproducible offline isolation.
- **Test:** `test_failures_paddleocr_offline_enforces_local_files_only`

### 6.3 Mid-Generation CUDA Out-of-Memory (OOM)
- **Attack Input / Event:** Complex image with high aspect ratio triggers `torch.cuda.OutOfMemoryError` during attention forward pass inside `generate()`.
- **Wrong Outcome:** Worker process enters a broken state with leaked CUDA allocations, failing all subsequent requests; supervisor does not reap the child.
- **Test:** `test_failures_cuda_oom_during_generation_reaps_worker_and_returns_503`

### 6.4 Truncated Spotting Sequence Emitting Partial Lines
- **Attack Input / Event:** `max_new_tokens` (e.g. 512) or `max_time_seconds` soft deadline fires while PaddleOCR-VL is emitting a line, leaving 3 of 8 location tokens and trailing text: `<|LOC_100|><|LOC_200|> Heading <|LOC_300|>`.
- **Wrong Outcome:** Parser extracts partial tokens and assigns corrupt/garbage boxes, or fails with `ValueError: not enough values to unpack`.
- **Test:** `test_failures_truncated_spotting_line_dropped_and_flagged_truncated`

### 6.5 Malformed VLM Output Returned as Empty Success
- **Attack Input / Event:** VLM reader backend (client mode) receives an invalid JSON payload, schema violation, or empty string from the upstream VLM gateway.
- **Wrong Outcome:** Front catches `ValidationError` or `json.JSONDecodeError` and silently falls back to `{text: "", lines: []}`, falsely certifying that the image contains no text.
- **Test:** `test_failures_vlm_malformed_json_fails_closed_with_error_not_empty_success`

### 6.6 Windows `set_per_process_memory_fraction` WDDM Driver Divergence
- **Attack Input / Event:** Under Windows WDDM, `torch.cuda.set_per_process_memory_fraction` allows allocations to exceed the fraction by paging into system RAM instead of raising `OutOfMemoryError`.
- **Wrong Outcome:** Allocations spill silently into host RAM, degrading latency by 100x without triggering the expected cap enforcement error.
- **Test:** `test_failures_windows_vram_fraction_supplemented_by_peak_allocation_checks`

---

## Pre-Mortem Test Mapping Summary Table

| Category | Test Name | Attack Sequence Covered |
|---|---|---|
| **Unicode** | `test_unicode_vietnamese_raw_preserved_verbatim_with_nfc_nfd_distinct_views` | NFC/NFD diacritics mismatch and preservation |
| **Unicode** | `test_unicode_stacked_combining_marks_bounded_and_valid_utf8` | Zalgo text and stacked combining diacritics |
| **Unicode** | `test_unicode_cjk_fullwidth_character_handling_and_hallucination_isolation` | CJK full-width forms and hallucinations |
| **Unicode** | `test_unicode_bidi_controls_reading_order_and_log_sanitization` | BiDi overrides and RTL reordering |
| **Unicode** | `test_unicode_zero_width_characters_retained_in_raw_and_stripped_in_plain` | Zero-width space and invisible separators |
| **Unicode** | `test_unicode_surya_markup_plain_text_derivation_without_math_loss` | Surya raw HTML/markup vs clean plain text |
| **Quantity** | `test_quantity_single_pixel_image_returns_clean_empty_lines` | 1x1 / empty image zero division |
| **Quantity** | `test_quantity_zero_text_image_returns_empty_lines_without_hallucination` | Clean image with zero visual text |
| **Quantity** | `test_quantity_thousands_of_lines_bounded_by_line_cap_and_frame_limit` | Microscopic text bomb / thousands of lines |
| **Quantity** | `test_quantity_box_coordinate_clamping_and_zero_area_rejection` | Inverted, negative, or degenerate boxes |
| **Identity** | `test_identity_coordinate_frame_mapping_inverts_cap_and_upscale_exactly` | Rescale inversion (cap -> upscale -> processor) |
| **Identity** | `test_identity_polygon_vertices_normalized_to_clockwise_convex_quad` | Bowtie self-intersecting quad polygon vertices |
| **Identity** | `test_identity_spotting_loc_tokens_strictly_bounded_and_eight_tuples_enforced` | LOC token range 0-1000 and 8-token tuples |
| **Identity** | `test_identity_micro_batch_strict_item_identity_and_ordering_retention` | Multi-image micro-batch item swap / cross-talk |
| **Identity** | `test_identity_handshake_verifies_reader_kind_revision_and_capabilities` | Worker handshake, revision, and capabilities |
| **Lifecycle** | `test_lifecycle_worker_crash_during_startup_releases_gpu_lease` | Crash mid-load releasing GPU lease |
| **Lifecycle** | `test_lifecycle_drain_stop_race_with_incoming_request_rejects_or_restarts_cleanly` | Queue drain teardown vs new arrival race |
| **Lifecycle** | `test_lifecycle_batch_deadline_kills_worker_process_and_frees_gpu_memory` | Deadline expiry during batch execution |
| **Lifecycle** | `test_concurrency_dual_service_lease_conflict_returns_503_without_cuda_init` | Two services on one 8 GB GPU |
| **Lifecycle** | `test_lifecycle_windows_job_object_ensures_zero_orphaned_descendant_processes` | Windows zombie process cleanup via Job Object |
| **Lifecycle** | `test_concurrency_ambient_cuda_visible_devices_rejected_by_managed_environment` | Ambient `CUDA_VISIBLE_DEVICES` rejection |
| **Protocol** | `test_protocol_frame_header_exceeding_max_limit_rejected_before_read` | Giant frame header rejection |
| **Protocol** | `test_protocol_partial_frame_eof_raises_structured_protocol_error` | Partial frame and abrupt pipe EOF |
| **Protocol** | `test_protocol_stdout_pollution_isolation_via_fd_redirection` | Stdout pollution by library prints/warnings |
| **Protocol** | `test_platform_path_containment_and_process_signals_cross_platform` | Windows vs Linux signals and path containment |
| **Protocol** | `test_platform_decompression_bomb_rejected_at_boundary_with_413` | PIL decompression bomb protection |
| **Protocol** | `test_platform_exif_orientation_normalized_consistently_with_box_coordinates` | EXIF orientation normalization in boxes |
| **Protocol** | `test_platform_non_rgb_image_modes_converted_to_rgb_without_distortion` | CMYK, palette, and alpha mode conversion |
| **Protocol** | `test_platform_animated_or_malformed_webp_fails_cleanly_with_image_invalid` | Animated / malformed WebP rejection |
| **Failures** | `test_failures_surya_offline_blocks_s3_requests_via_unroutable_env` | Silent S3 download prevention in Surya |
| **Failures** | `test_failures_paddleocr_offline_enforces_local_files_only` | HF offline gap prevention in PaddleOCR-VL |
| **Failures** | `test_failures_cuda_oom_during_generation_reaps_worker_and_returns_503` | Mid-generation CUDA OOM recovery |
| **Failures** | `test_failures_truncated_spotting_line_dropped_and_flagged_truncated` | Truncated spotting line drop and flag |
| **Failures** | `test_failures_vlm_malformed_json_fails_closed_with_error_not_empty_success` | VLM malformed JSON failure closure |
| **Failures** | `test_failures_windows_vram_fraction_supplemented_by_peak_allocation_checks` | Windows VRAM fraction behavior and peak checks |

---

# Implementer additions (R3-OCR-READERS, 2026-10-15)

Everything above is the Gemini catalogue, copied unchanged. Everything below is mine.

## Implementer invariant (fail-closed allowlist)

For every request the service returns **exactly one** of: (a) a result whose every image has `status: ok` and whose `lines` came from a reader output that parsed completely under a documented grammar; (b) a result flagged `truncated: true` that keeps only complete lines and says so; (c) a fixed-code error. There is no fourth outcome. Concretely:

1. **Intake allowlist.** An image is admitted only if it is a `data:` URI of an allowed media type, its signature matches, decoded bytes and pixels are within the profile bounds, it has exactly one frame and it decodes to RGB. Any other state is a fixed-code refusal before a worker is scheduled. The request schema is `extra="forbid"`, strict, depth-bounded and duplicate-key-free.
2. **Launch allowlist.** A local worker starts only when all hold, checked in this order by code that cannot be skipped: settings validated by the owning loader; `ResourceSettings` refusals pass; weights match the pinned manifest (file set, sizes, SHA-256) under `models/ocr`; the Python executable is a project-local OCR venv; the ambient CUDA environment is clean; the lease is held by the supervisor. The child environment is built from an allowlist of names, never copied from the parent.
3. **Output allowlist.** A reader output is accepted only through a parser that knows the whole grammar: Spotting rows are `text` followed by exactly eight `<|LOC_n|>` tokens, `0 <= n <= 1000`; a row that does not match is not guessed at. `lines: []` is returned only when the reader produced a complete, parsed, genuinely empty output (the model answered `</s>` at `eos`, or Surya returned zero lines). A reader that ran out of tokens or time with nothing complete returns `truncated: true`, never a bare empty success. A reply from a worker or VLM that fails its schema is an error.
4. **Frame allowlist.** Every worker frame carries the version, a generation and a kind, with an exact field set; a mismatch, a short frame, an oversize header, a duplicate key, NaN or an unknown kind kills the worker and fails the batch. Library output cannot reach the frame stream (fd redirection).
5. **Ownership.** Whoever acquired the lease releases it, only after the child is reaped; a lease is never released while the process may still hold VRAM. If reaping fails, the slot is marked stranded and refuses all further work.

Retained literals are classified in the configuration audit; none of the above numbers (frame bounds aside) is a deployment choice.

## Notes where the catalogue differs from a verified source reading

| Item | Note | Source |
|---|---|---|
| 3.1 | The catalogue allows "aspect padding" and a doubled upscale factor. Mapping is by **fraction of the image the model saw**, `n / 1000 * original_size`, so neither the long-side cap, the 2x Spotting upscale nor the processor's resize enters the formula and none can be applied twice. The test asserts invariance under those rescalings, not an inversion with factors. Whether the model scale is 0-1000 of its input and has no padding is **unverified**; O4 measures it against the v3 ground-truth boxes. Also, "1536 >= 1500" is right: the card's upscale applies only when both sides are below 1500. | model card `README.md:154-231`; A0 `paddle-spotting.jsonl` fields `input_size`, `model_input_size` |
| 3.2 | The catalogue asks to reorder vertices into a clockwise convex quad. The A0 rows are already clockwise from the top-left, and some quads are not rectangles. Reordering would claim geometry the model did not emit. The service keeps the emitted vertex order, derives `box` as the axis-aligned extent, and returns `polygon` only when it is simple (non-self-intersecting) and non-degenerate; otherwise `polygon: null`, text kept. | A0 `paddle-spotting.jsonl` (61 rows, script `.tmp/r3-ocr-readers/spot_grammar.py`) |
| 3.3 | Range is `0..1000` **inclusive** (1000 occurs in the A0 output; the vocabulary has 1001 tokens), not `0..999`. Eight tokens per row held for all 61 rows. | `added_tokens.json`; A0 output |
| 4.1 | The GPU lease is an OS file lock held on a descriptor (`gpu_lease.py:192-256`), so a killed *front* releases it by itself. The case to test is the *worker* dying: the supervisor must notice, reap and release; there is no `GpuLeaseStrandedError` for a worker death. The stranded path (`gpu_lease.py:731`) covers an unreleasable lease and is tested separately. | `gpu_lease.py` |
| 4.5 | The catalogue names a Windows Job Object. The repository precedent for killing a process tree is `taskkill /PID <pid> /T /F` on Windows and `killpg` on POSIX (`llama_build.py:498-560`, `sam3_process.py:655-674`). I follow that precedent (no new `ctypes` Job Object code) and test that no descendant survives. If the test shows an escaping descendant, a Job Object is the documented follow-up. | `llama_build.py`, `sam3_process.py` |
| 6.6 | Whether `set_per_process_memory_fraction` caps allocations on Windows WDDM under torch 2.14.0+cu130 is not documented in what I read. The worker therefore never relies on the cap alone: it checks `max_memory_allocated` against the budget after every batch and fails closed, and O4 measures the real behaviour with a deliberately small budget. | audit section 3; O4 |
| 5.4 | Worker cleanup uses no POSIX-only name at import or call time on Windows. | `llama_build.py:498-560` |

## Mapping: every catalogue item to an attempt-1 tracked test

Test files are under `tests/unit/`. "Batch" is the task batch that adds it. All run on CPU with labelled fakes; none claims live inference. Where the catalogue's test name is kept, the file name is given; renamed or merged tests say so.

| # | Test (catalogue name kept) | File | Batch | Notes |
|---|---|---|---|---|
| 1.1 | `test_unicode_vietnamese_raw_preserved_verbatim_with_nfc_nfd_distinct_views` | `test_ocr_text.py` | O1 | NFC and NFD inputs come out byte-identical in `text`; `plain_text` does not normalise; Hypothesis: no codepoint is added or lost except by the documented markup rule |
| 1.2 | `test_unicode_stacked_combining_marks_bounded_and_valid_utf8` | `test_ocr_text.py` | O1 | 64 stacked marks round-trip through the frame codec and the response encoder; lone surrogates are refused |
| 1.3 | `test_unicode_cjk_fullwidth_character_handling_and_hallucination_isolation` | `test_ocr_text.py` | O1 | full-width and CJK text is returned verbatim; the service does not fold width or filter scripts (a script filter is a client concern; documented) |
| 1.4 | `test_unicode_bidi_controls_reading_order_and_log_sanitization` | `test_ocr_text.py`, `test_ocr_service.py` | O1, O3 | reading order is the reader's order, never re-sorted by geometry unless `sort_lines` is set; log events carry codes and counts, never line text (asserted on captured logs) |
| 1.5 | `test_unicode_zero_width_characters_retained_in_raw_and_stripped_in_plain` | `test_ocr_text.py` | O1 | **Contradicts the invariant against normalisation if `plain_text` strips them.** Decision: `text` and `plain_text` both keep zero-width characters (stripping would be normalisation); the test asserts retention in both and that the markup rule alone changes `plain_text`. Renamed to `..._retained_in_raw_and_plain` |
| 1.6 | `test_unicode_surya_markup_plain_text_derivation_without_math_loss` | `test_ocr_text.py` | O1 | markup rule is the A0 `reader_lines` rule restricted to the tags Surya emits; `x < y` and `a<b` survive; entities are not decoded |
| 2.1 | `test_quantity_single_pixel_image_returns_clean_empty_lines` | `test_ocr_contracts.py` | O1 | 1x1 RGB/RGBA/palette PNG decodes and reaches a fake worker; the response is a valid empty result only because the fake worker answered empty at `eos` |
| 2.2 | `test_quantity_zero_text_image_returns_empty_lines_without_hallucination` | `test_ocr_text.py`, `test_ocr_supervisor.py` | O1, O2 | parser: `</s>` alone is a complete empty result (`lines: []`, `truncated: false`); a token-cap stop with no complete row is `truncated: true` (never bare empty); worker with zero Surya detections returns `[]` |
| 2.3 | `test_quantity_thousands_of_lines_bounded_by_line_cap_and_frame_limit` | `test_ocr_worker_wire.py`, `test_ocr_text.py` | O1, O2 | `max_lines_per_image` is a profile value; excess lines are cut with `truncated: true` and `line_limit` reason, never silently; the result frame bound is derived from the profile and an over-size frame is a protocol error |
| 2.4 | `test_quantity_box_coordinate_clamping_and_zero_area_rejection` | `test_ocr_text.py` | O1 | Hypothesis: every returned box satisfies `0 <= x1 < x2 <= W`, `0 <= y1 < y2 <= H`; a degenerate line keeps its text with `box: null`; text is never dropped for bad geometry |
| 3.1 | `test_identity_coordinate_frame_mapping_inverts_cap_and_upscale_exactly` | `test_ocr_text.py` | O1 | see note: invariance under cap and upscale; Hypothesis over sizes |
| 3.2 | `test_identity_polygon_vertices_normalized_to_clockwise_convex_quad` | `test_ocr_text.py` | O1 | renamed `test_identity_polygon_kept_in_emitted_order_and_bowtie_dropped`; see note |
| 3.3 | `test_identity_spotting_loc_tokens_strictly_bounded_and_eight_tuples_enforced` | `test_ocr_text.py` | O1 | 7 and 9 tokens, `LOC_1001`, text between tokens, non-digit index: each row refused as malformed (counted, flagged `truncated`/`malformed_rows`), never mis-assigned; Hypothesis grammar round-trip |
| 3.4 | `test_identity_micro_batch_strict_item_identity_and_ordering_retention` | `test_ocr_supervisor.py`, `test_ocr_service.py` | O2, O3 | every item has an id in the frame; a fake worker that returns items reversed or with a foreign id fails the batch; two concurrent requests never see each other's result |
| 3.5 | `test_identity_handshake_verifies_reader_kind_revision_and_capabilities` | `test_ocr_supervisor.py` | O2 | the `ready` frame must echo reader, revision, manifest hash, device and capabilities; any mismatch kills the worker. A request needing boxes against a reader without boxes is refused (`capability_unavailable`) |
| 4.1 | `test_lifecycle_worker_crash_during_startup_releases_gpu_lease` | `test_ocr_supervisor.py` | O2 | fake worker exits during load; lease released after reap; a second acquire succeeds at once |
| 4.2 | `test_lifecycle_drain_stop_race_with_incoming_request_rejects_or_restarts_cleanly` | `test_ocr_service.py` | O3 | deterministic gate holds the close; an arrival in the window either starts a new generation after the lease release or gets `service_busy`; never a broken pipe |
| 4.3 | `test_lifecycle_batch_deadline_kills_worker_process_and_frees_gpu_memory` | `test_ocr_supervisor.py` | O2 | real child process (fake worker script) that sleeps; deadline kills the process tree, the reap is proven (`poll()` not `None`), the lease is released; "frees GPU memory" is a live check in O4 (`not_run` on CPU) |
| 4.4 | `test_concurrency_dual_service_lease_conflict_returns_503_without_cuda_init` | `test_ocr_service.py` | O3 | a second lease holder on the same id: `gpu_lease_conflict`/`service_busy` and the fake worker was never spawned |
| 4.5 | `test_lifecycle_windows_job_object_ensures_zero_orphaned_descendant_processes` | `test_ocr_supervisor.py` | O2 | renamed `..._no_orphaned_descendants`; child spawns a grandchild; after the kill neither exists (Windows `taskkill /T /F`, POSIX `killpg`) |
| 4.6 | `test_concurrency_ambient_cuda_visible_devices_rejected_by_managed_environment` | `test_ocr_resource_settings.py`, `test_ocr_environment.py` | O1 | ambient `CUDA_VISIBLE_DEVICES`/`NVIDIA_VISIBLE_DEVICES` and a wrong `CUDA_DEVICE_ORDER` refused; the child env is built from an allowlist and sets `CUDA_DEVICE_ORDER=PCI_BUS_ID` |
| 5.1 | `test_protocol_frame_header_exceeding_max_limit_rejected_before_read` | `test_ocr_worker_wire.py` | O2 | stream stub counts `read` calls: none after an oversize header |
| 5.2 | `test_protocol_partial_frame_eof_raises_structured_protocol_error` | `test_ocr_worker_wire.py` | O2 | short header, short body, EOF between frames |
| 5.3 | `test_protocol_stdout_pollution_isolation_via_fd_redirection` | `test_ocr_worker_wire.py` | O2 | real subprocess: a script prints to fd 1 and `sys.stdout` after `protect_protocol_stream()`; the parent still decodes the next frame |
| 5.4 | `test_platform_path_containment_and_process_signals_cross_platform` | `test_ocr_settings.py`, `test_ocr_supervisor.py` | O1, O2 | `D:\`, UNC, `..`, backslash traversal and link escapes refused for every path field; the kill helper uses no POSIX-only name on Windows (AST/attribute test with `signal` patched) |
| 5.5 | `test_platform_decompression_bomb_rejected_at_boundary_with_413` | `test_ocr_contracts.py` | O1 | small PNG declaring a huge canvas: `image_too_large` (413) before pixel load; `Image.MAX_IMAGE_PIXELS` is not relied on |
| 5.6 | `test_platform_exif_orientation_normalized_consistently_with_box_coordinates` | `test_ocr_contracts.py`, `test_ocr_text.py` | O1 | `exif_orientation` is a profile value (`ignore` or `apply`); the response states which frame `image_size` and boxes are in; with `apply`, size and pixels are the transposed ones |
| 5.7 | `test_platform_non_rgb_image_modes_converted_to_rgb_without_distortion` | `test_ocr_contracts.py` | O1 | CMYK, P, L, I;16, LA, RGBA convert to RGB; alpha composites onto a profile-set background colour, never black by accident; CMYK checked against a known colour |
| 5.8 | `test_platform_animated_or_malformed_webp_fails_cleanly_with_image_invalid` | `test_ocr_contracts.py` | O1 | animated WebP/GIF-as-WebP, truncated and garbage WebP: `image_invalid` |
| 6.1 | `test_failures_surya_offline_blocks_s3_requests_via_unroutable_env` | `test_ocr_environment.py`, `test_ocr_artifacts.py` | O1, O2 | child env sets `S3_BASE_URL` to an unroutable loopback value and `HF_HUB_OFFLINE=1`; a missing or altered weight file refuses launch before any spawn |
| 6.2 | `test_failures_paddleocr_offline_enforces_local_files_only` | `test_ocr_worker_sources.py` | O2 | AST check: every `from_pretrained` call in the Paddle worker passes `local_files_only=True` |
| 6.3 | `test_failures_cuda_oom_during_generation_reaps_worker_and_returns_503` | `test_ocr_supervisor.py` | O2 | fake worker reports `oom`; the supervisor reaps the child, releases the lease, the request gets `resource_unavailable` (503), the next request starts a fresh worker |
| 6.4 | `test_failures_truncated_spotting_line_dropped_and_flagged_truncated` | `test_ocr_text.py` | O1 | incomplete last row dropped, earlier complete rows kept, `truncated: true`, `stop_reason` recorded |
| 6.5 | `test_failures_vlm_malformed_json_fails_closed_with_error_not_empty_success` | `test_ocr_vlm_reader.py` | O2b | invalid JSON, wrong schema, boxes over 1000, empty string, refusal text: all `reader_output_invalid`, none an empty success |
| 6.6 | `test_failures_windows_vram_fraction_supplemented_by_peak_allocation_checks` | `test_ocr_worker_sources.py` | O2 | fake `torch` object: after a batch whose peak exceeds the budget the worker reports `resource_unavailable`; live behaviour is O4 (`not_run` until then) |

Additional tracked tests beyond the catalogue (my own bug classes): duplicate JSON keys and NaN in requests and frames; request depth bound; `extra` fields refused; the `ocr` kind refuses a section from another service; `ResourceSettings` refusals 1, 2, 3, 5, 6, 9 and `budgeted`; every row of the configuration audit has an override and a refusal test; two-instance replica properties (`replicable: true` implies no shared state: asserted by a test that two services built from one profile share no module-level mutable state); a worker module may not import `image_correction`, `fastapi` or `pydantic` (AST); the supervisor never releases a lease before the reap (ordering test with an event log); Hypothesis properties for the frame codec round trip, the Spotting grammar, box mapping and the markup rule.
