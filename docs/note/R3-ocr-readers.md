# R3 OCR readers: the `ocr-v1` service

Purpose: one place for what the OCR service is, how to run it, what is verified. Batches O1-O5 of `tasks/R3_OCR_READERS_TASK.md` (decisions 363-366, 371; R-254, R-255). Verification: CPU unit tests verified; 8 GB GPU round (O4) verified live on Windows; Linux and H200 `not_run`.

## What it is

- One HTTP service per profile, `python -m image_correction.ocr_server --config <profile> --project-root <root>`. Readers: `surya` (Surya 0.17.1), `paddleocr_vl` (PaddleOCR-VL 1.6, tasks `ocr` and `spotting`), `vlm` (client of the configured VLM, no weights here).
- Routes: `POST /v1/ocr` (`{model, images: [data URI]}`, answer schema `ocr-v1` with `X-Ocr-Protocol` and `X-Ocr-Identity` headers), `GET /v1/service-info`, `GET /ready` (capacity, 503 while not ready), `GET /health` (liveness). Errors are `{"error":{"code":...}}` with a fixed code and status (`ERROR_STATUS` in `ocr_contracts.py`).
- `/health` body: `{"status":"ok","service":"ocr","protocol_version":"ocr-v1"}`; `503 {"status":"unavailable","reason":<code>}` only when a restart helps: the service failed (a setup failure, or every worker slot lost: `reader_failed`), is closed, or a reader process cannot be reaped (`cleanup_failed`). Load, saturation and an unloaded reader never fail it. `/health`, `/ready` and `/v1/service-info` never count against `max_concurrent_requests`.
- Request cap: `OcrBoundary` (ASGI) counts a request from its first body byte; `OcrService.capacity()` reads the same counter, so `/ready` `saturated` matches what a new request meets. The listener sets no uvicorn `limit_concurrency` (it counts idle keep-alive connections and would answer plain-text 503 on the signal routes).

## Runtime layout

- Local readers run as worker subprocesses (`ocr-worker-1`, framed JSON on stdin/stdout, `ocr_worker_wire.py`) in their own venvs: `.venv-ocr-surya` (`requirements-ocr-surya.txt`) and `.venv-ocr-paddle` (`requirements-ocr-paddle.txt`). Workers import neither `image_correction`, FastAPI nor Pydantic.
- Weights: `models/ocr/surya-0.17.1/...`, `models/ocr/paddleocr-vl-1.6-<revision>`; verified (size, hash) before every start. Cache `.cache/ocr`, temp `.tmp/ocr`.
- `ocr.resources.cpu_threads` is required. Decision 681 refuses any value outside the strict integer range 1 to 2,147,483,647 at profile load, before worker allocation. The ceiling comes from the native signed int32 argument. The worker validates the count and passes it through `wait_limits.bounded_int32` to `torch.set_num_threads`.
- CUDA profiles use `resources.share: time_shared`; `exclusive` on CUDA is refused by name (the host GPU lease is taken per load and released on drain; holding a GPU for the service lifetime needs the per-GPU ledger).

## Lifecycle and failure semantics

- Load on demand; stop when the queue drains (`unload: on_drain`); release proof is process exit (plus a zero allocator figure when the worker answered `shutdown`). A worker killed inside a batch has no figure and is not a cleanup failure once its exit is proven.
- The host GPU lease is taken before any child starts and released only after every child is reaped. A child that cannot be reaped strands the lease: `stranded`, `/health` 503, new work refused with `cleanup_failed`.
- A worker that loses protocol or its deadline is killed and replaced. When no slot can be restored the supervisor gives up: state `failed`, lease released, queued and new requests refused with `reader_failed`; recovery is a restart of the front.
- Process ownership: Windows puts each worker in a Job object with kill-on-close (`sam3_process_ownership.WindowsJob`; the worker pid in its `ready` report must be inside the Job); Linux workers arm `prctl(PR_SET_PDEATHSIG, SIGKILL)` and compare the parent pid after arming. A front that dies hard therefore cannot leave a worker holding VRAM.
- The reader interpreter directory must resolve (links, junctions, case) outside `.venv`, `models`, `.cache`, `.tmp`, `runs` and `.secrets`.

## Verification status

| Claim | Status |
|---|---|
| Wire, bounds, signals, admission, lifecycle, failure paths | verified, CPU tests with labelled doubles (`tests/unit/test_ocr_*.py`) |
| Native thread count at profile load and worker init (681) | CPU tests cover invalid and missing values, exact endpoints and the per-worker override with a Torch double ([implementation evidence](../../tasks/R3_NEG_FOLD_OCR_TASK.md#configuration-audit)). O4 predates this change. |
| Real listener keeps the signal routes JSON under idle connections and held requests | verified (`test_ocr_server.py`, real uvicorn on loopback) |
| Hard-killed front leaves no busy worker | verified on Windows (Job object); Linux `prctl` logic unit-tested with a libc double, real call `not_run` |
| Surya, PaddleOCR-VL and VLM accuracy and 8 GB latency, peak VRAM, release | verified live in O4 (task file, canonical `runs/r3-ocr-readers/`), before the O5 fixes |
| O5 fixes on the GPU, Linux, H200, multi-GPU | `not_run` |
| B4 (R3-SERVICE-RESOURCES): both committed OCR profiles pass `OCR_CAPABILITIES` and the host admission beside the reranker and restorer pool members (`test_pool_member_resources.py`); no OCR key changed | verified, CPU. The Paddle reader runs on Transformers and torch 2.14.0+cu130 (`requirements-ocr-paddle.txt`; no `paddlepaddle` package in `.venv-ocr-paddle`), so the audit note's `paddlepaddle-gpu` row was a planning-time reading; no live Paddle run in B4 (`not_run`) |
## OCR upstream observation and cloud verification readers

R-266 adds opt-in Gemini and Claude OCR service branches. The [Gemini example](../../configs/services/ocr-gemini.example.yaml) and [Claude example](../../configs/services/ocr-claude.example.yaml) are disabled. Activation needs the provider in `verification.attesting_providers`, `ocr.cloud.authorize_ocr_verification`, an approved model and expected upstream ID, a configured project credential, and an active UTC window with a positive call cap. A consuming profile must also list the provider before its reader factory will construct the client. The caller must request the versioned evidence response described in the [OCR contract](../../contracts/README.md).

The configured `ocr.cloud.ledger_path` is durable and project-local. All processes serving one provider budget use the same ledger on the owning service host. Provision one budget owner for each grant. Reservations are serialized, immutable for a given provider/window ID, and charged before dispatch. A timeout, ambiguous failure or cancellation may consume a reserved attempt. Overlapping windows in the same ledger, changed bounds or cap on an existing window, and exhausted or expired grants are refused. The SDKs make one attempt per reservation. Gemini uses the pinned client and Claude uses the fixed Anthropic origin. Both use bounded responses and the existing OCR queue, slots and drain lifecycle.

The paid ledger also requires `ocr.cloud.sqlite_driver`, `ocr.cloud.sqlite_minimum_version` and `ocr.cloud.sqlite_accepted_risk`. Both examples select `pysqlite3`, require at least `3.51.3` and declare `null` accepted risk. The configured driver qualifies the engine before use and owns each reservation connection. An unavailable driver or failed engine qualification returns `setup_refused`. Local and VLM OCR profiles use their existing reader settings.

For the OpenAI-compatible reader, `ocr.vlm.model_alias` selects the upstream route and `ocr.vlm.expected_upstream_model` pins the observed identity. Set both explicitly when migrating. The new identity digest binds the expected ID. A matched observation proves what the service reported for that read. Reader accuracy, latency and spending need separate live qualification. This change has synthetic request, refusal, quorum and provenance coverage.

