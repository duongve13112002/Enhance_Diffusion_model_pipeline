# SAM 3 Through Hugging Face Transformers

This document carries forward the API guidance from v0.5. Verify every symbol against the selected library release and write the outcome in [research notes](note/README.md) before implementation. Source IDs refer to [the source register](sources.md).

## Sprint 3 verified implementation

Official Transformers 5.17.0 documentation and tagged source were inspected on 2026-09-12. They confirm `Sam3Model`, `Sam3Processor`, text prompts, positive/negative pixel-XYXY box inputs, `post_process_instance_segmentation`, `get_vision_features` and `vision_embeds`. The processor returns original sizes for postprocessing, while model-forward box tensors are processor-normalized internally. The cached vision value is a structured `Sam3VisionEncoderOutput`, not one interchangeable tensor.

The manually gated `facebook/sam3` snapshot is pinned at revision `3c879f39826c281e95690f02c7821c4de09afae7` with exact hashes for all 10 Transformers files. The duplicate native `sam3.pt` is excluded. The shared project `.venv` has verified Transformers 5.17.0, PyTorch 2.14.0+cu130 and TorchVision 0.29.0+cu130. Windows/RTX 5070 live text/box/combined/multi/no-detection/occlusion, micro-batch, parity and transient-process lifecycle gates pass. See [N007](note/N007-sprint3-sam3-transformers-planning.md) and the [Sprint 3 report](../tests/SPRINT3_TEST_REPORT.md).

## Required integration path

Use the image concept-segmentation path with `transformers.Sam3Model` and `transformers.Sam3Processor`. This is not a renamed wrapper around the native repository API. [S01]

| Work | Symbol or interface to verify |
|---|---|
| Load model | `Sam3Model.from_pretrained` |
| Load processor | `Sam3Processor.from_pretrained` |
| Text prompt | `processor(images=..., text=..., return_tensors=...)` |
| Box prompt | `input_boxes`, `input_boxes_labels` |
| Forward | `model(**inputs)` or its supported cached equivalent |
| Output conversion | `processor.post_process_instance_segmentation` |
| Feature reuse | `model.get_vision_features`, `vision_embeds` in forward |

Keep metadata such as original sizes out of model inputs if the selected signature does not accept it. Do not cast integer token IDs to floating point when placing a batch on a device. Verify outputs rather than assuming every object is one tensor. [S02][S04]

## Do not mix different SAM interfaces

The image concept path is distinct from `Sam3TrackerModel`/`Sam3TrackerProcessor` and video tracking. A generic `pipeline("mask-generation")` must not be assumed to provide the same text-to-instance behavior. Point support in another branch does not authorize `input_points` in the selected image processor. [S05]

Native imports such as `sam3.model_builder` and methods such as `set_image`, `set_text_prompt` or `reset_all_prompts` do not belong to this default backend. Migrating earlier code requires replacing the adapter and model artifacts, not just its configuration label.

## Artifacts and dependencies

Resolve the configured local Hugging Face snapshot, normally under `<project_root>/models/sam3/`. The candidate repository is `facebook/sam3`; the snapshot must contain compatible configuration, processor/tokenizer files and weights, not merely a native `sam3.pt` file. Respect gated access and license conditions. [S05][S06]

Downloads, when supported and authorized, belong to the project setup/bootstrap stage and project model root. Normal inference resolves a completed local snapshot and does not silently download missing pieces. See [model storage](model-storage.md).

The snapshot destination is configurable only below the project root. Bootstrap verifies or atomically adopts the exact pinned allowlist at that destination before considering a download; a non-empty invalid folder fails and is never replaced. An external SAM endpoint has no client-side model path and is accessed only through its versioned transport contract.

Use the isolated project `.venv`. The service-specific requirement/lock profiles preserve dependency ownership without duplicating the compatible environment. Verify the Transformers release, PyTorch build and actual GPU driver/runtime together. Do not copy the native repository's Python/CUDA prerequisites as if they were automatically the minimum for Transformers. Missing compatibility must be resolved or reported, not hidden by falling back to SAM 2 or the native API.

## Coordinates and postprocessing

Application boxes are canonical-source normalized `[x0,y0,x1,y1]`. The processor interface described in the inherited sources expects pixel XYXY boxes; the adapter converts once and records the mapping. Processor-prepared tensors may use a different normalized representation for the raw forward pass. Do not bypass preprocessing with an incompatible box format. [S02][S04]

Postprocess with the source `(height,width)` to obtain actual instance masks on the original canonical canvas and pixel boxes. Raw query outputs or mask logits are not application masks. Do not apply sigmoid/threshold or box scaling twice. Use the tested official postprocessor. [S02][S03]

The inherited configuration describes a default image resolution of 1008, with caveats for custom resolutions. Resizing a file smaller before a processor upsizes it does not necessarily reduce encoder work. Custom resolution is an explicit experimental preset requiring quality regression tests, not a silent OOM workaround. [S01][S17]

## Reuse and resources

For multiple concepts on one unchanged source, reuse vision features when the selected API supports it. Keep the actual returned structure and verify cached/uncached parity within documented tolerances. Cache keys include pixel hash, crop transform, processor/checkpoint revision, resolution, dtype and relevant settings. A modified source invalidates the cache. Text/decoder work still exists per query. [S04]

If the pinned version has no valid cache path, use correct uncached inference and record the performance limitation. Micro-batching queries is optional and memory-limited. Independent images can be distributed through the dynamic GPU worker pool; masks participating in one coupled edit are not separate scene-edit jobs.

For CPU-only agent testing, test adapter contracts and coordinate logic without pretending live inference occurred. Real GPU commands remain explicit and never run in the default suite. Managed inference keeps its parent lightweight and launches Torch/SAM in a transient child per compatible batch. IPC is bounded JSON framing, never pickle. Every child uses project-local offline cache/temp/JIT paths and must exit/reap before the batch returns; Windows uses a kill-on-close Job Object and Linux uses parent-death/process-group ownership. The final 8 GB run observed a 3.77 GB peak child working set and 2,994 MiB peak board VRAM, then zero child residency. Logical reference deletion or allocator cache clearing alone is not accepted as teardown evidence.

The managed worker separates startup from inference (R2 WP5, user decision on [N028](note/N028-sam3-cold-start-deadline.md)). After it reads its batch frame, the child imports Torch/Transformers, loads the pinned snapshot, places it on the device and sends one `ready` frame. The parent bounds spawn-to-ready by `segmentation.worker_startup_timeout_seconds` and ready-to-result by `segmentation.request_deadline_seconds`, each also bounded by the caller's absolute deadline. A startup overrun is reported as `startup_timed_out` (HTTP 504, `WorkerStartupTimeoutError`) and the support stage maps it to `sam_startup_timed_out`; an inference overrun remains `deadline_exceeded`. A result without a prior `ready` frame is a protocol error. The HTTP deadline, direct admission, `Sam3ExternalClient` timeouts built from settings, support-assembly SAM timeouts and the smoke/parity clients use `end_to_end_deadline_seconds` (startup plus request for managed SAM; an external profile must set startup to `null`); an external `request_deadline_seconds` is therefore the remote end-to-end budget and must include the remote service's cold start, so `configs/external-sam3.example.yaml` uses 300 s. Startup plus request must fit the 600 s `SamRequest.timeout_seconds` wire bound, and `correction.service.support_timeout_seconds` must be at least that end-to-end value. Development profiles use 180 s startup (covering the roughly 100 s cold import in N028) and 120 s inference. The R2 WP5 live smoke recorded worker startup of 8.3-9.5 s and worker inference of 1.5-2.7 s per generation (`runs/r2-wp5-sam3-smoke/sam3-live-smoke.json`), 2,994 MiB peak board use and a return to 0 MiB; that run was warm and did not reproduce the cold case.

The managed worker also has a distinct aggregate response budget, no larger than its frame bound. It sizes results against canonical JSON framing while candidates are constructed, retains only a budgeted top set of raw PNGs and processes mask tensors one index at a time rather than materializing an entire mask collection. If a complete candidate set cannot fit, its query returns the explicit `resource_limited` status with no candidates; it never emits a partial prefix or converts an otherwise valid model result into an opaque IPC failure.

The worker child runs the server's own code (the general rule is in [gpu-execution.md](gpu-execution.md)): its `PYTHONPATH` and the launch field `package_root` are the directory the server imported `image_correction` from, and a child that imports another tree (for example the venv's editable install while the server runs from a worktree) refuses with `setup_required` before reading its batch. A failure names itself without message or payload: the child writes `sam3_worker_failed code=<code> error=<Class[:code][<-Cause]>` to its owned log and sends the same diagnostic in its error frame; the server logs `sam3_segment_failed code=<code> error=<diagnostic> worker=<child diagnostic>` (R3 count run of 2026-10-14: every contract-0.2 request failed as HTTP 500 because the child parsed it with a contract-0.1 tree).

The lightweight API parent and external client validate compressed inputs without pixel decoding. `max_image_pixels` defaults to 16,777,216 and is enforced by ASGI, direct managed-service admission, the external client and live smoke; Pillow decompression-bomb signals and larger declared/container dimensions are rejected. Format, size and a bounded EXIF orientation field are read through one shared lazy-header validator, validation runs off the API event loop inside the same absolute request deadline, and full pixel loading remains isolated to the transient child or explicit external service.
