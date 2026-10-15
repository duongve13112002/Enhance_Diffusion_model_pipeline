# R3-OCR-READERS task (Phase A; decisions 363(2), 364, 366, 367, 315, 336; R-261 T7, R-262, R-254, R-255)

Status: **Step 0 only. No code, install, model load or GPU use has happened.** Waiting for the PM to read the plan and answer the questions.

## Brief header (decision 336)

- **Goal:** one OCR reader microservice with versioned HTTP protocol `ocr-v1` that returns lines (text, confidence where the library gives it, box where it gives one), with three selectable reader backends: Surya 0.17.1 and PaddleOCR-VL 1.6 (each in its own existing venv, device a profile value: cpu or cuda, GPU ids, per-GPU VRAM budget, under the host-local GPU lease) and the configured VLM (client of the existing VLM service, no second model host, PM message 2); measured live on the 8 GB laptop GPU. The PaddleOCR-VL task prompt (`OCR:`, `Spotting:` and the other model-card tasks) is a validated profile value; `Spotting:` is the default where boxes are needed (PM message 1, user: "prompt là spotting").
- **Done check:** the finish line below, every item checkable from a test, a report or command output.
- **Scope (one owner per file):** new `src/image_correction/ocr_*.py` (settings, contracts, supervisor, server, standalone worker scripts), `config.py` (new `ocr` section and `ocr` service-profile kind only), `cli.py` (one command), `configs/services/ocr-*.example.yaml`, `configs/artifacts/` (OCR pins), `requirements-ocr-*.txt`, `tests/**/test_ocr_*`, `contracts/`, `docs/` and `docs/note/` for this service. PM-owned files (`tasks/STATUS.md`, `PROJECT_CONTEXT.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md`) are not edited.
- **Run limit:** Step 0 is read-only apart from this file. After approval: CPU tests in the worktree, a bounded CPU smoke per reader, then one planned 8 GB GPU round (Batch O4) through the `gpu-live-run` skill. No paid call and no network beyond the pinned documentation reads.
- **Trivial:** no.

## Step 0

### 1. Unknowns and failure modes

What exists (verified in the files named):

- Both venvs hold **CPU-only torch**: `.venv-ocr-surya` torch 2.14.1+cpu, transformers 4.57.6, surya_ocr 0.17.1, pillow 10.4.0; `.venv-ocr-paddle` torch 2.14.1+cpu, transformers 5.19.0, pillow 12.3.0 (listed from `Lib/site-packages` dist-info). Neither has fastapi, uvicorn or `image_correction`. `.venv-embedding-gemma2` has torch 2.14.0+cu130 and the package, so the existing "whole service runs inside the reader venv" pattern does not fit OCR. GPU use needs a CUDA torch wheel in both OCR venvs: a dependency change that only the PM coordinates (CLAUDE.md section 4).
- Weights: `models/ocr/surya-0.17.1/{text_detection/2025_05_07,text_recognition/2025_09_23}` (each has `manifest.json`, 1.5 GB total) and `models/ocr/paddleocr-vl-1.6-c5630abae1d940eafe0697512a0325494b02ab42` (1.8 GB). No artifact manifest, no requirements file and no committed profile exists for either (grep over the worktree: only `tasks/DECISIONS_INDEX.md` mentions `models/ocr`).
- A0 scripts (`scripts/r3_a0/ocr_readers.py`, `ocr_boxes.py` in `r3-phase-a0`, read-only) are the only reader code: standalone, CPU, one process per run. They are the reference for the worker, not shipped code.

Failure modes found so far (each becomes an attempt-1 tracked test or an explicit refusal):

1. **Surya silently downloads.** `S3DownloaderMixin`/`download_directory` (`surya/common/s3.py`) fetches from `S3_BASE_URL` (`https://models.datalab.to`) whenever `manifest.json` or a listed file is missing. `HF_HUB_OFFLINE=1` does not stop it (it uses `requests`). The front must verify manifest, file set, sizes and hashes before launching a worker, and the worker environment must point `S3_BASE_URL` at an unroutable loopback address.
2. **Surya device handling is import-time and string-exact.** `settings.TORCH_DEVICE_MODEL` is computed at import (`surya/settings.py:33-52`); the bf16 check in `foundation/loader.py` compares `device == "cuda"` exactly (so `"cuda:1"` skips it); `is_flash_attn_2_supported` calls `torch.cuda.get_device_capability()` for the current device; `torch.cuda.empty_cache()` hits the current device (`detection/__init__.py:155`, `foundation/__init__.py:913`). So one process serves exactly one device, started with `torch.cuda.set_device(N)` and `TORCH_DEVICE=cuda`, never `cuda:N` strings. This forces a worker process per GPU slot.
3. **Surya default CUDA batches are large:** recognition 256, detection 36, encoder chunk 32768 (`foundation/__init__.py:70-72`, `detection/__init__.py:25`), plus a static KV cache sized by batch. On 8 GB these must be explicit profile values, and the peak is unknown until measured.
4. **Surya dtype:** `loader.py` maps a requested float16 to bfloat16 and otherwise picks bf16 (fp16 only if bf16 is unsupported). The profile dtype set is therefore smaller than the usual one; refused values need a test.
5. **PaddleOCR-VL pathological decodes:** A0 CPU run had a 3,326 s image. Three levers, all profile values: `max_new_tokens` (card example 512, no card guidance per task); transformers' `generate(max_time=...)` stopping criterion (`MaxTimeCriteria`, `generation/stopping_criteria.py:93`, `generation/configuration_utils.py:146`, installed 5.19.0), a cooperative soft deadline checked per generated token; and a hard deadline that kills and restarts the worker process (lifecycle path). A result cut by either limit is returned with `truncated: true`, and only complete lines are kept (a half-written Spotting line has no full coordinates). **New finding:** the snapshot's `generation_config.json` sets `"use_cache": false`, so the A0 runs (and the model-card example) decode without a KV cache, which makes every new token re-process the whole sequence; this may explain the pathological times. Whether `use_cache=True` is supported and gives the same text is a hypothesis for O0 (CPU, one image) and O4; `use_cache` is therefore a profile value, not a source choice.
6. **PaddleOCR-VL `Spotting:` output grammar is not documented in any page I could read.** The model card (`README.md:154-231`; HF page fetched, same text) shows the call (`Spotting:`, `max_pixels = 2048*28*28`, 2x LANCZOS upscale when both sides are below 1500 px, `max_new_tokens=512`, decode without `skip_special_tokens`) and lists the other prompts (`OCR:`, `Table Recognition:`, `Formula Recognition:`, `Chart Recognition:`, `Seal Recognition:`), but not the output text; the PaddleOCR-VL pipeline page (160,610 characters, all read) has no spotting section. `added_tokens.json` has `<|LOC_0|>` to `<|LOC_1000|>` (1001 tokens). Secondary sources (search summaries, not primary) say: four vertices, eight location tokens per line, normalised coordinates, reading order. Vertex order, whether a token is `LOC_n` with n in 0-1000 of the (possibly upscaled) input, and the separator between lines are **assumptions** until the A0 Spotting run note or the O0 probe shows real output. I will read the A0 worker's note rather than repeat its run. The coordinate frame matters: the box is relative to the image the model saw (after the service's long-side cap and Spotting's 2x upscale and the processor's own resize), so it is mapped as `fraction * original size`, which is independent of the resize if the scale really is 0-1000 of the input.
6b. **VLM-as-reader (third backend).** The VLM gateway admits only the WP10 request envelope (`vlm_gateway.py:63-75`: model, messages, n, stream, response_format; images only as `data:image/(png|jpeg|webp);base64,…`), so a reader prompt must be an ordinary chat request through the project client (`qwen_client.py` `QwenClient.request_validated`) with a JSON-schema `response_format`. Failure modes: the A0 WebP 400 (convert every image to PNG before sending); Qwen3-family coordinates are relative 0-1000 `bbox_2d [x1,y1,x2,y2]` (secondary sources only: Voxel51 Qwen3.5 plugin docs, a Qwen3-VL runner; nothing found on OCR text with boxes for Qwen3.5), so the same "scale is an assumption until measured" rule applies; a 2B model may emit invalid JSON, boxes over 1000, or text it did not read (it hallucinated no text in A0 but recall was 18/42); output is validated against a schema and a malformed reply is an error, never an empty success; the VLM service owns the GPU lease and residency, so the OCR front takes no lease and no GPU claim for this backend (`resources.device: cpu`, `cap: none`, `share: exclusive`, refusal 1 satisfied); non-loopback hops use HTTPS and a service key (CLAUDE.md section 8).
7. **Two incompatible dependency stacks** (transformers 4.57.6 and 5.19.0): the workers import nothing from `image_correction` and never share a process.
8. **Image intake:** decompression bombs, EXIF orientation, CMYK/palette/animated/WebP (the A0 WebP 400 defect is the VLM server, not this service), and the coordinate frame: boxes must be returned in the caller's original pixels, with the scale from the shrink-only long-side cap (A0 used 1536) and Spotting's 2x upscale undone.
9. **Lifecycle:** a worker killed while loading or holding the lease; the lease must belong to the supervisor and be released only after the child is reaped; unload when the queue drains; an unload failure strands the lease (existing `GpuLeaseStrandedError` pattern).
10. **Concurrency:** one worker per slot cannot overlap requests; the admission and micro-batching claim needs measured evidence (section 8). Whether PaddleOCR-VL `generate` batches several images (padding side, per-image pixel counts) is unverified and may be reported `unsupported`.
11. **Determinism:** Surya CPU text was identical across two A0 runs (22/22). GPU bf16 equality is not expected and is measured, not assumed.
12. **Text semantics:** Surya returns markup-like text; A0 scoring removes markup (`ocr_review.reader_lines`). The protocol returns raw `text` and a `plain_text` with the markup rule documented; no Unicode normalisation of Vietnamese text in the service.
13. **Surya weight dirs contain `training_args.bin`** (a pickle). Must be shown never loaded by the inference path, and excluded from or pinned in the artifact manifest.
14. **Licences:** Surya code GPL-3.0-or-later, weights modified OpenRAIL-M; PaddleOCR-VL Apache-2.0; use stays non-commercial R&D (A0 note, decision 346).

### 2. Questions (ranked by impact, recommended default first)

1. **CUDA torch in the two OCR venvs.** Without it GPU is impossible (decision 363(2)). Approve the PM-coordinated install into `.venv-ocr-surya` and `.venv-ocr-paddle` of the same torch/torchvision pin as `.venv-embedding-gemma2` (2.14.0+cu130), through `python -m pip` with wheel and cache paths under the project root, recorded in `requirements-ocr-*.txt`? A CUDA wheel also runs on CPU, so the A0 CPU numbers stay reproducible. Surya's metadata allows `torch>=2.7,<3`, `transformers>=4.56.1`, `pillow<11` (METADATA), so the pin is compatible on paper; the flash-attn extra is not installed and stays refused. **Default: yes; I do not install anything before your answer.**
2. **How the service adopts `resources` (ordering constraint).** Options: (A) wait for R3-SERVICE-RESOURCES B0-B2; (B) build now against the audit's exact block shape (`docs/note/R3-service-resources-audit.md` section 4), importing one shared `ResourceSettings` model from a new `resource_settings.py` that contains only B0's pure model and refusals 1, 2, 3, 5, 6, 9, 10 with no behaviour change to other services, so B0 extends the same class instead of creating a second one; (C) OCR-private fields now and a later migration (duplicate config, rejected). Until B2, the service supports `share: exclusive | time_shared` and refuses `budgeted`; `lease_directory`/`lease_timeout_seconds` sit in the OCR section as the two keys B2 moves to the host profile (same names). **Recommend (B)**, with the rule that whichever of B0 and this task merges first owns `resource_settings.py`; a conflict at integration is resolved by the PM, never by a second copy. If you prefer (A) this task stops after Batch O1's CPU-only parts.
3. **Third backend: the configured VLM as a reader (PM message 2).** Recommend yes, as `reader: vlm` in the same service: it is a client of the existing VLM service through the project Qwen client (no model host, no weights, no lease, no second copy; on 8 GB the VLM is already resident in the pipeline so no model swap; on L40S/H200 a larger Qwen reads through the same code). Whether its boxes are usable is open until the A0 box-quality numbers exist; until then `service-info` reports `boxes: unverified` for it and the backend is not offered to a role that needs boxes. **Default: build it in Batch O2b, after the two local readers, gated on the A0 numbers.** Not building it means roles that need only text on 8 GB pay a model swap for Surya or Paddle.
4. **Accuracy pass rule for "GPU vs the stored CPU results".** GPU numerics differ, so exact text equality is not a valid gate. Recommend: report per reader the v2 lenient/strict recall (A0: Surya 18/42 and 17/43, PaddleOCR-VL 20/42 and 13/43) on GPU, plus per-line text changes against the stored CPU run; the check is **no worse than the CPU score by more than 2 lines of 42 lenient** per reader (a regression alarm, not a quality claim; R-261 quality gates are measured elsewhere). Scored against v2 (frozen); v3 only if the user confirmation page has been answered by then. **Default: this rule; tell me if the tolerance should differ.**
5. **Reader selection and ensembles.** Recommend **one service codebase, one reader per running instance** (the profile's `reader`), not one process hosting several: a service has one resource claim, and no reader alone reaches half of the scored lines, so the leak check (R-261 T7) in the pipeline will call several instances and union the lines. Reasons: separate venvs and dependency stacks, separate VRAM budgets, and the 8 GB rule of one heavy model at a time (two local-model instances time-share the GPU lease). **Default: yes.** Union logic is a client concern, out of scope here.

**Comparison of the three readers and the roles they fit.** Numbers are the A0 scores on the frozen v2 set (42 lenient / 43 strict scored lines; CPU for Surya and PaddleOCR-VL `OCR:` mode, GPU for the 2B VLM, text only; box columns are what is verified today). Role fit is my reasoning, not measured; the GPU round and the A0 box numbers replace it.

| | Surya 0.17.1 | PaddleOCR-VL 1.6 | Configured VLM (Qwen3.5-2B on 8 GB) |
|---|---|---|---|
| A0 lenient / strict | 18/42, 17/43 | 20/42, 13/43 (`OCR:`) | 18/42, 10/43 |
| Time (A0) | 100 s for 22 images on CPU | 8,207 s on CPU, `use_cache` false | 34 s for 22 images on GPU |
| Boxes | verified: 4-point polygon, bbox, confidence per line | `Spotting:`: documented as supported, format unverified; `OCR:`: none | unverified (A0 measuring) |
| Confidence | yes, per line | no | no |
| Extra model host | yes, worker process and 8 GB swap | yes, worker process and swap | no (already resident) |
| Known weakness | fragments on busy images; GPL code, OpenRAIL-M weights | CJK output on Latin/Vietnamese images; very long decodes | weakest on Vietnamese diacritics (strict 10/43) |
| Fits | leak/watermark localisation (boxes + confidence to build a mask); first choice for box roles | recall companion in a union (best lenient), text with boxes via Spotting once verified | text-requirement check on 8 GB without a swap; cheap pre-screen; larger Qwen on L40S/H200 may do all three roles |
| Poor fit | text requirement with diacritics when a fragment must match a string (fuzzy match needed) | any latency-bound step on CPU | box-based masking until boxes are measured |

Roles: **(1) reference text and watermark leak check (T7, zero leaks):** needs recall and positions, so Surya plus PaddleOCR-VL `Spotting:` in a union, the VLM as a third vote if its boxes verify. **(2) text requirement check ("the sign says X"):** needs strict text, boxes optional; Surya first (best strict), VLM for no-swap checks on 8 GB. **(3) OCR ground-truth help (offline labelling):** maximum recall with positions for the confirmation page: all three, union, Surya and Spotting boxes.

### 3. Plan

**Design (recommended):**

- **Front** (project `.venv`): FastAPI app `ocr-serve` (CLI in `cli.py`), `ocr-v1`: `POST /v1/ocr/lines` (up to a profile-set number of images per request, each a base64 data URI with media type; `extra="forbid"`, strict models, bounded JSON depth, same inbound-security wrapper and byte-bounded ASGI boundary that DINO reuses from `embedding_server`), `GET /v1/service-info` (reader id and revision, device topology, dtype, cap kind, `boxes`/`confidence` capability, batching capacity, release-proof class), `GET /healthz`. Per image result: `image_size`, `reader_input_size`, `text`, `plain_text`, `lines[{text, confidence|null, box|null, polygon|null}]` in original-image pixels. Error codes in the DINO style (`invalid_request`, `image_invalid`, `image_too_large`, `service_busy`, `gpu_lease_conflict`, `request_timeout`, `resource_unavailable`, `setup_refused`).
- **Worker** (one standalone script per reader, run by the reader venv's python, importing neither `image_correction` nor `fastapi`): framed JSON protocol on stdin/stdout (the pattern of `editor_worker_protocol.py`, own version string `ocr-worker-1`), `ready`/`result`/`error` frames, bounded frame size. The worker sets `torch.cuda.set_device(N)` and, for `cap: allocator_fraction`, `torch.cuda.set_per_process_memory_fraction(budget/total)` after the lease and before load (DINO pattern, `dino_backend.py:195-266`), checks `mem_get_info` against `budget + reserve`, reports `max_memory_allocated` per batch, and exits on close. Release proof is `process_exit` (child reaped, board VRAM back to baseline), plus the DINO `memory_allocated == 0` check before exit where the worker can run it.
- **PaddleOCR-VL task:** `ocr.task` is a validated enum of the model-card tasks (`ocr`, `spotting`, `table`, `formula`, `chart`, `seal`); prompt strings are artifact-bound constants keyed by task. `ocr-v1` defines `lines` only for `ocr` (text lines split on newlines, no boxes) and `spotting` (lines with boxes, after the O0 grammar probe); the other four are accepted by the schema, returned as raw `text` with `lines: []` and `service-info` `task_output: markup`, and are not measured or claimed. Committed profiles: `spotting` (default where boxes are needed) and `ocr`. Generation values are profile fields: `max_new_tokens`, `max_time_seconds` (soft, passed to `generate(max_time=...)`), `use_cache`, `do_sample` false.
- **VLM reader** (client mode, same front, no worker): builds a chat request (image as PNG data URI, reader prompt, JSON-schema `response_format` of `{lines:[{text, bbox_2d}]}`) and sends it through the project Qwen client to the configured VLM endpoint (`ocr.vlm.{endpoint,model,credential}` as in the other VLM client profiles; HTTPS and service key when not loopback; the sampler fields come from the existing runtime adapter table, temperature 0). Coordinates assumed 0-1000 relative, mapped to original pixels; the scale is validated by the A0 numbers before `boxes: true` is reported.
- **Supervisor** (front; local readers only): one worker slot per `(gpu_id, worker_index)`; lease taken by the parent before the child starts (`GpuLeaseManager`, `gpu-lease/2`, as DINO and the embedding factory do), released after the child is reaped; start on demand, stop when the owned queue drains; deadline kills the process group and fails the request with `request_timeout`; micro-batching window and queue depth are profile values; backpressure returns `service_busy`.
- **Devices:** `resources.device` cpu or cuda; GPU ids physical PCI-bus integers with `CUDA_DEVICE_ORDER=PCI_BUS_ID` and refusal of ambient `CUDA_VISIBLE_DEVICES` (`validate_managed_cuda_environment`); `workers_per_gpu`; per-GPU `gpu_vram_budget_bytes` and `gpu_reserve_bytes`. Unknown device or fewer GPUs than declared: clear failure, nothing silently ignored.

**Batches (two task-file lines per step; reviewers per CLAUDE.md section 13; high risk: two fresh reviewers, pre-mortem first):**

| Batch | Scope | Needs |
|---|---|---|
| O0 | Pre-mortem by a fresh other-family agent (classes: Unicode/spelling, coordinates/frames, concurrency/lifecycle, protocol/platform, failures, lease ownership); the implementer states the fail-closed allowlist invariant and turns the catalogue into tracked tests. Read the A0 Spotting note first; only if it lacks the raw output, run a one-image Paddle `Spotting:` probe (CPU, output saved under `runs/`) to fix the grammar, vertex order, scale and truncation behaviour, and test `use_cache=True` against `False` on that image (text equality and seconds); confirm `training_args.bin` is never read by the Surya loader. Dependency change from question 1 done by the PM. | answers 1, 3 |
| O1 | `ocr` settings section, `ocr` service-profile kind (`SERVICE_PROFILE_KINDS`, `STANDALONE_SECTIONS`), wire contracts, `resource_settings.py` per question 2, artifact manifests and `requirements-ocr-*.txt`, committed example profiles (cpu, 8 GB cuda, H200 cuda for each reader, spotting variant), refusal and override tests, Hypothesis tests for the wire parser, the box scaling/frame mapping and the Spotting parser. No model load. | answer 2 |
| O2 | Worker scripts and framed protocol, supervisor, artifact verification before launch, offline enforcement, lease ownership, kill/restart on deadline; tests with a labelled fake worker (never reported as live) and process-lifecycle tests (no `faulthandler_timeout`); bounded real CPU smoke: Surya on two A0 images, PaddleOCR-VL on one image with a small `max_new_tokens`. | O1 |
| O2b | VLM reader (client mode): schema, prompt, PNG conversion, box mapping, malformed-reply refusal, tests with a labelled fake VLM endpoint; one live check against the managed VLM on 8 GB in O4. Uses the A0 box-quality numbers (read, not repeated). | O2, A0 box note |
| O3 | Server, `ocr-serve` CLI, micro-batching and admission, `service-info`, inbound security, concurrency tests (separate from acceptance tests), Windows and Ubuntu neutrality (paths, signals, process termination), Ubuntu CI. | O2 |
| O4 | Live 8 GB GPU round via the `gpu-live-run` skill and `configs/preflight`: see measurements below. H200/Linux: `not_run`. | O3, GPU free, no FLUX/VLM resident |
| O5 | Two fresh single-pass reviewers, mutants (about 3-10 on changed lines), docs once at acceptance: `docs/README.md`, `contracts/README.md`, `configs/README.md`, `docs/dependencies-and-environments.md`, `docs/model-storage.md`, `docs/gpu-execution.md`, `tests/CPU_GPU_TEST_PLAN.md`, a new `docs/note/N0xx` index entry, `implementation-notes.md`, CLAUDE.md/AGENTS.md only if a rule changes (both together). | O4 |

**Live measurements (O4), per reader, per profile:** cold load seconds, per-image warm seconds on the 22 A0 text images (inputs by hash, shrink-only 1536 long side), peak board VRAM (1 s `nvidia-smi` sampling) and worker `max_memory_allocated`, peak host RAM, temperature; unload: child reaped, board VRAM to baseline, lease released; a deliberately tiny budget must produce a clean `resource_unavailable` (cap enforcement proof); a second heavy lease holder must make the service answer `service_busy`/`gpu_lease_conflict` and never load alongside it; concurrency run (N concurrent requests, timeline showing admission overlap and one coalesced batch, or `unsupported` stated with the real capacity); repeat-run determinism; accuracy per the answer to question 4; CPU-versus-GPU speed ratio on the same images. Figures are written into the note only if produced by the run.

**Finish line (all checkable):**

1. `ocr-v1` contract file and tests: valid, malformed, oversize, duplicate-key, depth and extra-field requests refused; boxes/confidence capability flags match the reader.
2. Surya and PaddleOCR-VL start from committed profiles with device cpu and cuda, GPU ids and per-GPU budget taken from the profile (PaddleOCR-VL in `spotting` and `ocr`); the VLM reader starts from a committed profile with no GPU claim; a non-default override test and a refusal test for every row of the audit below.
3. Offline proof: a missing/changed weight file refuses launch before any worker starts; the worker environment cannot reach `S3_BASE_URL`; test shows no network use.
4. Lifecycle: start on demand, stop on drain, kill on deadline, lease released after reap, stranded-lease path tested; no process left after any test.
5. Concurrency: separate test files for overlap/backpressure, with the section-8 statement of real capacity.
6. Live 8 GB report with timings, peaks, release proof and accuracy table as above, each marked `verified` or `not_run`.
7. Hypothesis properties (derandomised `ci` profile) for wire parsing, frame mapping and the Spotting grammar, plus the pre-mortem catalogue as tests.
8. `ruff format --check`, Ruff, mypy once on the changed files; focused tests through the test-slot limiter; worktrees do not run the full suite.
9. Configuration audit table filled row by row with test names; every retained literal classified.
10. Temp trees removed, servers and workers stopped, nothing left under `.tmp/` except cited reports.

## Task brief

- **Task name:** R3-OCR-READERS
- **Responsible role:** implementer (Step 0 author); reviewers named by the PM
- **Task difficulty and assigned model:** high risk; Claude Code CLI, Sonnet 5.5 for Step 0 (no other model or effort set)
- **Reasoning effort and reason:** not explicitly set
- **Preloaded skills:** `config-audit` (before runtime edits), `gpu-live-run` (Batch O4), `handoff-report` (final report)
- **Current status:** Step 0 written, awaiting PM
- **What was already done:** the inputs listed below were read; nothing was changed or run
- **Expected output:** brief header above
- **Constraints and security cautions:** project `.venv` for the front; OCR venvs only for workers; every cache, temp and weight path inside the project root; `.secrets/` untouched; service key from an ignored file, never logged; no paid API
- **What must not be repeated:** the A0 CPU readers (stored in `runs/r3-phase-a0/`); do not re-derive the resources block (cite the audit)
- **Ignored evidence paths:** `runs/r3-phase-a0/` reader outputs and scores (`b3-20261015-122838`, `b4-20261015-124712`), `evaluation-data/r3-a0/ocr-ground-truth-v2.json` (sha256 `e2ed006c…7668`) and its images, `.venv-ocr-surya`, `.venv-ocr-paddle`, `models/ocr/`, any `configs/**/*.local.yaml`

### Research required before code

Answered below from source and notes: Surya device/dtype/batch/download/output; PaddleOCR-VL dtype/prompts/pixels/token ids. **Still open before code** (Batch O0): Spotting output grammar and vertex order (primary source: the PaddleOCR repository or paper, plus one probe); whether PaddleOCR-VL `generate` batches several images correctly; Windows behaviour of `set_per_process_memory_fraction` under the pinned torch with the CUDA wheel (same pin as DINO, which cites the torch 2.14 docs in the audit); Surya fp16/bf16 behaviour on the actual GPU (compute capability recorded by preflight); whether `torch.cuda.set_device` plus `TORCH_DEVICE=cuda` covers every Surya call site (grep found none outside the current device).

### Configuration impact

New top-level `ocr` section (validated pydantic model with `extra="forbid"`, same shape in every committed profile, no source defaults for deployment choices) and service-profile kind `ocr`. Every field below needs schema, profile value, override test and refusal test:

- **Model identity:** `reader` (`surya` | `paddleocr_vl` | `vlm`), artifact manifest id/revision/hash (artifact-bound; local readers), `weights_path` (under `models/ocr`), `python_executable` (project-local OCR venv), `task` (`ocr` | `spotting` | `table` | `formula` | `chart` | `seal`, PaddleOCR-VL), `ocr.vlm.{endpoint,model,credential_file,reader_prompt,box_scale}` (VLM reader only; credential in ignored `.secrets/`, never read by an agent).
- **Generation (PaddleOCR-VL):** `max_new_tokens`, `max_time_seconds`, `use_cache`, `do_sample`.
- **Device/resources (audit block):** `device`, `gpu_ids`, `workers_per_gpu`, `gpu_vram_budget_bytes`, `gpu_reserve_bytes`, `ram_budget_bytes`, `cpu_threads`, `share`, `cap`, `lifecycle.{unload,idle_timeout_seconds,release_proof}`; `gpu_lease.{lease_directory,lease_timeout_seconds}` until B2.
- **Inference:** `dtype`, `attention_implementation`, `max_long_side`, `detector_batch_size`, `recognition_batch_size`, `foundation_max_tokens`, `max_new_tokens`, `min_pixels`/`max_pixels`, `spotting_upscale_threshold`, `sort_lines`.
- **Service:** `max_images_per_request`, `max_image_pixels`, `allowed_media_types`, `max_request_bytes`, `max_response_bytes`, `max_queue_depth`, `batch_window_seconds`, `max_batch_images`, `request_timeout_seconds`, `worker_start_timeout_seconds`, `worker_close_timeout_seconds`, `api` listener and inbound security (as `DinoApiSettings`).
- **Paths:** cache, temp and output directories, all validated to stay inside the project root after link resolution.
- **Not changed:** no other service's keys, no ceiling constants (decision 315: budgets, batch sizes, timeouts and counts are profile values with no `le=` constant), no new host-set membership before B2.

## Completion report

(To be filled at handoff.)

### Research evidence

| Question | Source (file plus version) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Surya device selection, dtype | `.venv-ocr-surya/Lib/site-packages/surya/settings.py` (0.17.1), `foundation/loader.py:25-60`, `common/predictor.py` | raw | `TORCH_DEVICE` read at import; bf16 default, fp16 only if bf16 unsupported and device is exactly `"cuda"`; requested fp16 becomes bf16 | source-verified |
| Surya batch sizes and memory | `foundation/__init__.py:65-72`, `detection/__init__.py:25`, `recognition/__init__.py:41-43,340-440`, `settings.py:55-90` | raw | cuda defaults 256 / 36 / chunk 32768; overridable by env or call arguments (`recognition_batch_size`, `detection_batch_size`); no memory cap; `empty_cache` at `detection/__init__.py:155`, `foundation/__init__.py:913` | source-verified |
| Surya download path | `surya/common/s3.py` (0.17.1) | raw | downloads from `S3_BASE_URL` if `manifest.json` or a listed file is missing; uses `requests`, not the HF offline switch | source-verified |
| Surya inference location | `grep` for `INFERENCE_URL`, `openai`, `docker`, `vllm` in installed `surya/` | grep | no match: 0.17.1 runs in process. The audit's "recognition goes to a separate server" came from master docs and does **not** describe the installed version | source-verified (corrects `R3-service-resources-audit.md` section 3 row Surya) |
| Surya output schema | A0 note row b (`TextLine` `polygon`/`bbox`/`confidence`, `surya/recognition/schema.py:10-35`, `common/polygon.py:10-57`) | summary of an existing note | text, 4-point polygon, bbox, confidence; page-relative in the input pixels | source-verified (A0) |
| Surya determinism | A0 note row b (`b4-20261015-124712`) | summary | CPU text identical across two runs on 22/22 images | experiment (CPU only) |
| PaddleOCR-VL dtype, tasks, pixels | `models/ocr/paddleocr-vl-1.6-…/README.md:154-231`, `config.json` | raw | `torch_dtype` bfloat16; prompts `OCR:`/`Spotting:` etc.; spotting `max_pixels` 2048*28*28, 2x upscale below 1500 px; OCR default 1280*28*28; `max_new_tokens` 512 in the card | documented |
| PaddleOCR-VL location tokens | `added_tokens.json` (1004 entries with `LOC_`; `<|LOC_0|>` id 100297 to `<|LOC_1000|>`) | raw | the vocabulary has 1001 location tokens | source-verified |
| Spotting output grammar | HF page `PaddlePaddle/PaddleOCR-VL-1.6` (fetched, summarised by the fetch tool), `paddleocr.ai/.../PaddleOCR-VL.html` (all 160,610 characters), search summaries of arXiv 2601.21957 and the vLLM recipe | summary | primary pages give the prompt and call parameters but **no output format**; secondary summaries say eight location tokens (four vertices), normalised, reading order | **assumption** until the A0 note or the O0 probe |
| Other model-card tasks | HF page and local `README.md:197-204` | raw | `OCR:`, `Table Recognition:`, `Formula Recognition:`, `Chart Recognition:`, `Spotting:`, `Seal Recognition:` | documented |
| Soft decode deadline, cache | installed transformers 5.19.0 `generation/configuration_utils.py:146,401`, `stopping_criteria.py:93`; snapshot `generation_config.json` | raw | `max_time` exists; snapshot sets `use_cache: false`, `eos_token_id` 2, `pad_token_id` 0 | source-verified; effect of `use_cache=True`: **assumption** |
| Image processor defaults | snapshot `preprocessor_config.json` | raw | `min_pixels` 112896, `max_pixels` 1003520 (= 1280*28*28), `patch_size` 14, `merge_size` 2, `resample` 3 | source-verified |
| Qwen3.5 box convention | search summary (Voxel51 Qwen3.5 plugin docs; Qwen3-VL runner file) | summary | 0-1000 relative coordinates, `bbox_2d [x1,y1,x2,y2]`; nothing on OCR text with boxes | **assumption** until A0 box numbers |
| VLM request envelope | `vlm_gateway.py:63-75`; `qwen_client.py` (class list) | raw | only chat completions with the WP10 envelope; PNG/JPEG/WebP data URIs | source-verified |
| PaddleOCR-VL GPU support, flash-attn | model card `README.md:233-245`; audit section 3 row Paddle | raw / existing note | transformers path needs only torch; flash-attn optional and not installed | documented |
| OCR venv contents | `pyvenv.cfg` and dist-info listing of `.venv-ocr-surya`, `.venv-ocr-paddle`, `.venv-embedding-gemma2` | raw | CPU torch in both OCR venvs; no fastapi; gemma2 venv is cu130 | source-verified |
| CPU baselines and scores | `docs/note/R3-phase-a0-measurements.md` (r3-phase-a0 worktree) rows b | existing note | Surya 18/42 lenient, 17/43 strict, 100.5 s; PaddleOCR-VL 20/42, 13/43, 8,206.8 s (CPU) | experiment (A0) |
| Resource block and refusals | `docs/note/R3-service-resources-audit.md` sections 4-5 | existing note | block shape, refusals 1-10, B0-B5 | design proposal approved by 366 |
| Hard VRAM cap pattern | `dino_backend.py:195-266,423-467` | raw | lease, baseline, `set_per_process_memory_fraction`, `mem_get_info`, peak check, allocated==0 proof | source-verified |
| Lease API | `gpu_lease.py:697-830` (`gpu_lease_manager_from_settings`, `LeasedBackendFactory`, stranded-lease handling) | raw | usable by the supervisor as-is | source-verified |
| Worker protocol pattern | `editor_worker_protocol.py:1-30` | raw (header) | framed JSON with bounded frame size, versioned id | source-verified |

### Configuration audit

Planned rows, **not yet implemented or tested** (the final table replaces this one with test names). Retained-literal classes in the last column are the intended ones.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| Reader choice | `ocr.reader` | enum (`surya`, `paddleocr_vl`, `vlm`); must match artifact manifest and venv; `vlm` forbids `resources.device: cuda` | `ocr-surya-*.example.yaml`, `ocr-paddle-*.example.yaml` | planned | configurable |
| Weights, revision, hashes | `ocr.artifact`, `ocr.weights_path` | contained in `models/ocr`, hashes verified before launch | per profile | planned | artifact-bound |
| Device, GPU ids, workers | `ocr.resources.{device,gpu_ids,workers_per_gpu}` | audit refusals 1, 2, 8, 10 | cpu, 8 GB, H200 | planned | configurable |
| Per-GPU VRAM budget, reserve | `ocr.resources.{gpu_vram_budget_bytes,gpu_reserve_bytes}` | audit refusal 3; no `le=` ceiling | 8 GB value measured in O4 | planned | configurable |
| Cap and sharing | `ocr.resources.{cap,share}` | allocator_fraction or none; `budgeted` refused until B2 | per profile | planned | configurable |
| Lifecycle | `ocr.resources.lifecycle.*` | audit refusal 6 | on_drain | planned | configurable |
| Lease directory and timeout | `ocr.gpu_lease.*` | under `.tmp`, local filesystem | per profile | planned | configurable |
| dtype, attention | `ocr.dtype`, `ocr.attention_implementation` | reader-specific allowed set; flash-attn refused | per profile | planned | configurable |
| Batch sizes, token caps | `ocr.{detector,recognition}_batch_size`, `foundation_max_tokens`, `max_new_tokens` | positive integers, no source maximum | measured values | planned | configurable |
| Pixel caps, Spotting upscale | `ocr.{max_long_side,min_pixels,max_pixels,spotting_upscale_threshold}` | positive | A0 1536; card values | planned | configurable |
| Paddle task prompt | `ocr.task` | model-card enum; `lines` claimed only for `ocr`, `spotting` | `spotting`, `ocr` | planned | configurable |
| Task prompt strings (`OCR:`, `Spotting:`, ...) | code constant keyed by task name | exact strings from the model card | n/a | planned | artifact-bound |
| Paddle generation | `ocr.{max_new_tokens,max_time_seconds,use_cache,do_sample}` | positive / bool; no source ceiling | per profile | planned | configurable |
| VLM reader endpoint, model, prompt, box scale | `ocr.vlm.*` | HTTPS and key unless loopback; credential file under `.secrets/`; scale positive | loopback example | planned | configurable |
| Location token range 0-1000 | code constant | checked against `added_tokens.json` | n/a | planned | artifact-bound |
| Wire id `ocr-v1`, worker id `ocr-worker-1`, frame limits | contract constants | parser bounds | n/a | planned | protocol-bound |
| Request limits, queue, batching window | `ocr.service.*` | positive; cleanup less than request deadline | per profile | planned | configurable |
| Timeouts | `ocr.service.{request,worker_start,worker_close}_timeout_seconds` | finite, positive | per profile | planned | configurable |
| Listener, keys, TLS | `ocr.api.*` | as DINO | loopback test profile | planned | configurable |
| Project-local paths | `ocr.{cache,temp}_path` | containment after link resolution | `.cache/ocr`, `.tmp/ocr` | planned | safety-bound |
| Offline guard (`S3_BASE_URL` unroutable, `HF_HUB_OFFLINE=1`) | worker environment builder | always on, no switch | n/a | planned | safety-bound |

## Handoff

- **Current status:** Step 0 complete, stopped for PM approval.
- **What was already done:** read CLAUDE.md sections 4-8, `PLATFORM_GPU_RULES`, the resources audit, A0 note and scripts, the DINO settings/backend/server, the lease module, both OCR venvs and weight dirs, Surya 0.17.1 source, the PaddleOCR-VL model card and generation config, the VLM gateway; documentation reads on the Spotting format (HF page, PaddleOCR pipeline page) and the Qwen3.5 box convention (search summaries). Applied PM messages 1 and 2 (Paddle task as a profile value; VLM as third reader).
- **What the next agent must do:** wait for answers to questions 1-5, read the A0 Spotting and 2B box notes, then run Batch O0.
- **What must not be repeated:** the source reading above; A0 CPU runs.
