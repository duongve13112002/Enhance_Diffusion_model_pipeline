# N007: Sprint 3 SAM 3 Transformers Planning

Status: baseline implemented and Windows/RTX 5070 live-verified; Linux/H200 live pending. Owner: project PM. Created, updated and accessed: 2026-09-12. Supersedes no earlier note.

## Question and purpose

Which artifact, library boundary, service contract and validation gates should Sprint 3 use to turn validated audit regions into trustworthy source-canvas segmentation masks and edit-support artifacts?

This note supports the detailed Sprint 3 plan, dependency decision, artifact bootstrap, SAM service/client boundary, geometry conversion, feature reuse, GPU smoke and user decision gates. It distinguishes documented APIs and repository metadata from installed or live-tested behavior.

## Inspected primary sources

- [Transformers 5.17.0 SAM 3 documentation](https://huggingface.co/docs/transformers/v5.17.0/model_doc/sam3) documents `Sam3Model`, `Sam3Processor`, text prompts, positive/negative boxes, original-size postprocessing and reusable vision features. It also identifies 1008 pixels as the intended image resolution and warns that custom resolutions may reduce accuracy.
- [Transformers 5.17.0 processor source](https://github.com/huggingface/transformers/blob/v5.17.0/src/transformers/models/sam3/processing_sam3.py) exposes image, text, box and box-label inputs. Its instance postprocessor accepts score/mask thresholds plus `(height, width)` target sizes and returns masks, boxes and scores.
- [Transformers 5.17.0 model source](https://github.com/huggingface/transformers/blob/v5.17.0/src/transformers/models/sam3/modeling_sam3.py) exposes `get_vision_features(pixel_values)` and accepts `vision_embeds` in `Sam3Model.forward`. The cached value is a structured `Sam3VisionEncoderOutput`, not a generic tensor.
- The official [facebook/sam3 Hugging Face repository](https://huggingface.co/facebook/sam3) is manually gated and requires the user to accept its terms/contact-sharing flow. Public metadata inspected anonymously on 2026-09-12 reported immutable revision `3c879f39826c281e95690f02c7821c4de09afae7`, Transformers support, a roughly 3.44 GB `model.safetensors`, processor/tokenizer files and a separate native `sam3.pt` file.
- The [SAM License](https://github.com/facebookresearch/sam3/blob/main/LICENSE) governs model-material use and redistribution. Product owners must accept and review it; this project note is not legal advice or evidence of account acceptance.
- PyPI identifies [Transformers 5.17.0](https://pypi.org/project/transformers/5.17.0/), [PyTorch 2.14.0](https://pypi.org/project/torch/2.14.0/) and [TorchVision 0.29.0](https://pypi.org/project/torchvision/0.29.0/) as current releases for the planning date. TorchVision documents 0.29 as the paired release for PyTorch 2.14. These are candidates pending installation and API/live verification, not approved locks.
- The [official PyTorch CPU wheel index](https://download.pytorch.org/whl/cpu/torch/) was rechecked on 2026-09-12 and exposes exact `torch==2.14.0+cpu` CPython 3.12 wheels for Windows AMD64 and manylinux 2.28 x86-64. CPU CI uses that index only for its dedicated SAM test profile, avoiding a global extra index and preserving real adapter coverage.
- A closed [Transformers custom-resolution issue](https://github.com/huggingface/transformers/issues/42331) confirms that resolution changes must remain aligned with the ViT configuration. A separate [BF16 compile regression report](https://github.com/huggingface/transformers/issues/47228) shows why Sprint 3 should begin with eager inference and treat `torch.compile` as an optional measured optimization rather than a baseline requirement.

## Documented API findings

1. The required backend is `Sam3Model` plus `Sam3Processor`; the native `sam3` package, tracker/video API and a generic mask pipeline are not interchangeable with this image concept-segmentation contract.
2. Application boxes remain normalized source-space XYXY. Before calling the processor, the adapter converts them once to absolute source-pixel XYXY. The processor normalizes its model inputs internally; raw `Sam3Model.forward` box inputs use the processor-produced normalized representation.
3. `input_boxes_labels` uses `1` for a positive box, `0` for a negative box and an internal padding value. Point prompts are not part of the selected processor call signature and are outside the proposed Sprint 3 contract.
4. `post_process_instance_segmentation` returns original-canvas binary masks, absolute XYXY boxes and scores when passed processor-derived original sizes. The adapter must not resize or threshold those outputs twice.
5. Multiple text concepts for one unchanged image can share `get_vision_features` output. Cache identity must include image hash/crop, model and processor revisions, resolution, dtype and attention configuration. The cache is job-scoped and is destroyed at task completion; no idle GPU residency is permitted.
6. SAM segments visible content. Empty results do not independently prove that an object is absent. Missing-object placement, future footprints, global support and protected-region conflicts remain application logic, not invented SAM masks.

## Selected baseline

- Artifact: only the Transformers-compatible files from `facebook/sam3`, pinned to one reverified immutable revision. Prefer `model.safetensors`; do not also download the native `sam3.pt` unless a separately approved use requires it.
- Environment: reuse the project root `.venv` while exact dependency and ABI checks pass, per user decision; split only if a real conflict is demonstrated. Keep SAM-specific requirements and platform wheel evidence while all cache/temp/wheel/build roots remain project-local.
- Candidate libraries: Python 3.12, Transformers 5.17.0, PyTorch 2.14.0 and TorchVision 0.29.0. Select the exact CPU/CUDA wheel source only after verifying Windows RTX 5070 and Linux H200 compatibility; never mix wheels from incompatible indexes.
- Execution: eager `torch.inference_mode()` with SDPA, batch size one on the 8 GB development profile, BF16 as the first GPU candidate and configurable FP16/FP32 fallbacks. Do not enable `torch.compile`, custom resolution or FlashAttention by default before parity and resource evidence.
- Resolution: keep the documented 1008-pixel model configuration for the first correctness baseline. A smaller preset is a separate experiment with accuracy/parity evidence, not a silent OOM fallback.
- Service behavior: keep admission/scheduling in a lightweight parent and run Torch/SAM inside a transient supervised child. Start the child for one compatible batch generation, release job-scoped features, then graceful-stop/terminate/kill and reap it immediately. Cache clearing, Python reference deletion and scheduler-thread exit are not lifecycle proof. Independent images may use separate configured process supervisors; queries for one image share one feature computation.
- Selection: return all bounded candidates above configured thresholds with stable IDs, masks, boxes and scores. The application applies trusted ROI/identity evidence and returns review on ambiguity; the highest confidence alone does not select a `selection=one` target.

## Proposed service and artifact contract

The managed-local and optional external service paths should share one versioned request/response schema. A request binds an image ID/hash/size, ordered query IDs, text and/or source-pixel boxes, box labels, thresholds, model/processor identity and deadline. A response returns per-query candidate IDs, original-canvas mask identity, absolute and normalized boxes, score, dimensions and backend provenance.

Local application artifacts remain lossless uint8 PNG masks (`0=preserve`, `255=allowed/selected`) plus a JSON manifest. For an external service, transport encoding is a user decision: the recommended baseline uploads bounded image bytes without a remote URL and returns bounded lossless mask payloads plus metadata, after which the application validates and owns the materialized artifacts. Arbitrary filesystem paths and model-controlled output locations are forbidden.

## Required validation

- CPU/no-model: normalized-to-pixel half-open conversion, non-square images, bounds, empty boxes, prompt batching, stable IDs, output validation, mask binary/dimension checks, selection ambiguity, host intersection, placement/global policy, protected conflicts, cache keys/invalidation, timeouts and cleanup with test doubles.
- Artifact/bootstrap: gated-download failure, anonymous denial, Python-only token handoff, exact immutable file set, staging/integrity/atomic promotion, safetensors preference and no normal-inference network access.
- Dev GPU: real text, positive-box, negative-box/combined and multi-instance fixtures; no-detection path; original-size masks; cached/uncached parity; BF16/FP16 evidence; continuous peak RAM/VRAM sampling; child exit/reaping; startup/inference/teardown; zero idle compute-process residency.
- Cross-platform: CPU/static CI on Windows and Ubuntu. Windows RTX 5070 live results do not certify Linux H200; the H200 build/runtime/live gate remains separately reported.
- Quality: measure instance coverage, false positives, boundary IoU or reviewed edge quality, selection correctness and support-mask validity. A successful import, HTTP response or nonempty mask is not the acceptance criterion.

## Risks and open decisions

- Gated access will fail until the user accepts the repository terms on the same Hugging Face account represented by the ignored token.
- The model artifact and CUDA wheel stack consume several gigabytes. Actual project-root disk capacity and the 8 GB VRAM fit must be measured, not assumed.
- BF16 eager is a candidate, not live evidence. Operator support, attention backend, dtype and memory behavior require the exact installed stack.
- A remote SAM service needs an explicit binary/mask wire format and HTTPS credential policy. Shared local paths do not work across backends.
- Text prompts may be too broad for identity-sensitive edits. Candidate selection must preserve review paths rather than forcing a mask.
- Support composition can enlarge beyond a visible SAM mask. That enlargement requires deterministic policy/provenance and cannot silently cross protected regions.

## User decisions and added constraints

On 2026-09-12 the user confirmed gated model access, approved controlled acquisition and bounded RTX 5070 testing, required external-service support, approved conservative candidate selection and requested generated ordinary/edge-case fixtures. The user prefers the shared root `.venv`; implementation may split only if exact dependency/ABI evidence proves a conflict. The service must handle multiple calls concurrently rather than processing an eligible workload strictly sequentially. On one GPU this requires bounded concurrent admission and compatible micro-batching; multiple GPUs use parallel workers. Every live test must unload/stop resources afterward.

The user also requested removal of the GitHub Actions Node 20 warning. Replace checkout/setup-python with verified Node 24 action releases pinned by full commit SHA and observe Windows/Ubuntu CI.

The user then generalized concurrency to every project service. Audit of the delivered Qwen path found one forced parallel slot and no shared in-flight leases. Sprint 3 corrected the gap: validation/profiles now require at least two slots, the supervisor uses reference-counted leases, CPU tests prove overlapping isolated audits and the Windows live gate observed 4.659 seconds of request overlap. This is backend in-flight concurrency evidence, not a CUDA-kernel parallelism claim.

Service process isolation and virtual-environment isolation are separate decisions. The approved default is one shared root `.venv` when exact dependencies and native ABIs coexist. Each service still owns a distinct process, configuration, model/cache/temp/build/run roots and dependency profile. A service-specific `.venv` is introduced only for a demonstrated version/ABI conflict, a deployment artifact that must be independently packaged, or a security boundary that the shared environment cannot satisfy. This avoids duplicate Torch/model-adjacent packages without hiding per-service dependency ownership.

The planning evidence above was followed by installed and live implementation work. Functional segmentation and batch-size-two concurrency passed on Windows/RTX 5070, while lifecycle review found that logical in-process unload retained several gigabytes of RSS until the CLI exited. That finding required and produced the transient child-process design verified below; the earlier in-process lifecycle claim is superseded.

## Implementation and live verification

The exact 10-file Transformers snapshot was acquired through the project Python credential boundary, hash-verified and promoted under `models/sam3/`; native `sam3.pt` was excluded. The shared root `.venv` resolved without conflict at Transformers 5.17.0, PyTorch 2.14.0+cu130 and TorchVision 0.29.0+cu130. The Windows wheel closure is recorded separately from Linux.

The implemented adapter calls the verified processor/model/postprocessor APIs, preserves integer prompt tensors, supports text/box/combined batches and switches between real cached vision features and an uncached pixel path. The managed/external service contract uses bounded binary multipart input plus strict JSON/lossless-mask output. The ASGI integration test proved that two simultaneous HTTP calls reach one compatible backend batch rather than being serialized by the event loop. Release review then extended admission to cover multipart upload through inference and one absolute deadline across upload, parse, validation and scheduling; slow uploads, disconnects and timeout paths release their slot.

The child response path now has an explicit aggregate budget no larger than the IPC frame. The adapter converts raw masks one index at a time, retains only response-budgeted PNG data and restores only complete query results that fit canonical JSON. An indivisible candidate set that cannot fit returns `resource_limited` with no misleading prefix; the final protocol encoder remains a defense-in-depth bound.

The lifecycle remediation replaced managed in-process heavy inference with a transient child per compatible batch. The parent uses bounded framed JSON IPC, a project-local offline environment, finite deadline/kill/reap escalation and OS ownership. Actual Windows tests exercised Job Object kill-on-close and full member enumeration, including the venv launcher's real descendant. Linux parent-death/process-group code is CPU-tested but not live-certified.

The final Windows/RTX 5070 run passed all six semantic cases plus a batch-size-two concurrent pair. Continuous sampling observed 3,768,426,496 bytes peak child RSS, 3,826,823,168 bytes peak parent-plus-child RSS and 2,994 MiB peak board VRAM. All seven child generations exited with code zero and were reaped; after close no child remained and board memory returned to the observed 0 MiB baseline. Cached/uncached output reached minimum binary IoU 0.999703 with exact candidate counts, boxes and scores. See the [Sprint 3 report](../../tests/SPRINT3_TEST_REPORT.md).

## Candidate encoding and response admission (PERF-006, R-261)

The adapter ranks by score and clipped box before encoding when the bounds prove that each mask satisfies the PNG size limit and every intermediate candidate set fits the staging budget. It checks every raw mask for valid shape, binary values and nonzero area. It encodes contenders at the cutoff to preserve the PNG digest tie-breaker. Requests outside the proven bounds use the original staging sequence, including its `resource_limited` outcome if a transient candidate exceeds the staging budget.

The adapter and worker update the exact canonical frame size by replacing one complete query at a time. The worker keeps the original request/query order when the budget forces an explicit refusal. The service still validates complete responses at callback admission. CPU fixtures cover byte parity and exact frame boundaries. Synthetic eight-mask timings are postprocessing measurements. Live latency and quality for this change are `not_run`.
