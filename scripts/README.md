# Project Commands and Remaining Script Deliverables

The installed `image-correction` console entrypoint and `python -m image_correction` provide bounded project-local commands:

- `doctor --project-root . --config configs/dev.yaml` validates the project environment/configured paths without reading credentials or loading models.
- `service-info` returns the truthful unconfigured orchestrator contract with no claimed model, capability or quality evidence.
- `qwen-bootstrap --project-root . --config <profile>` verifies the immutable Qwen/projector/runtime already present without network or credential use.
- `qwen-bootstrap ... --download` permits the configured acquisition or source build for that command only. Add `--use-hf-token` only when Hugging Face authentication is required. Linux source builds also accept bounded `--build-jobs` and repeatable `--cuda-architecture` values.
- `qwen-live-smoke --fox-image <runs/...png> --car-image <runs/...png> --output-dir <runs/...>` starts the managed service, runs the same schema against two different images, writes private evidence and stops the server.
- `qwen-audit-smoke --source-image <runs/...png> --original-prompt <text> --output-dir <runs/...>` runs one full V06 AuditPlan validation and stops the server.
- `qwen-concurrency-smoke --first-image <runs/...png> --second-image <runs/...png> --output-dir <runs/...>` proves two image-bearing requests use shared leases and overlapping backend slots, then stops the server.
- `sam3-bootstrap --project-root . --config <profile>` verifies the exact Transformers snapshot offline. Add `--download --use-hf-token` only for an explicitly authorized gated acquisition.
- `sam3-live-smoke --fixture-dir <runs/...> --output-dir <runs/...>` runs the generated semantic/concurrency matrix with continuous parent/child/GPU sampling and requires every compute generation to exit and be reaped.
- `sam3-serve --config <profile>` runs the selected `segmentation.service` ASGI boundary. It is available only to a managed-local profile, uses its configured bind address and finite Uvicorn limits, and closes every owned worker when the server returns or fails.
- `python -m image_correction.sam3_parity --project-root . --config <profile> --fixture <runs/...png> --output-dir <runs/...>` compares cached and uncached feature paths using binary-mask IoU without persisting source bytes or masks.
- `editor-bootstrap --project-root . --config <profile>` verifies the already-acquired exact SDXL Inpainting snapshot offline. Acquisition is deliberately not a side effect of this command.
- `editor-live-smoke --request-manifest <runs/...json> --output-dir <runs/...> --confirm-live` accepts only an `r1-editor-live-smoke-v1` artifact. It hash-binds one project-local SOURCE image, the selected local-editor service identity, backend and full resolved configuration before running the real SDXL qualification. Service-level concurrency uses the separate `editor_concurrency_smoke` harness so a direct adapter list batch cannot certify independent requests.
- `editor-serve --service-id <id> --config <profile>` starts exactly the selected managed local editor service. The service ID, ASGI bind limits, base qualification report and concurrency report are profile-controlled and hash-verified before ASGI composition; external and unqualified backends fail closed.
- `flux2-live-qualification --config <profile> --route-id <flux route> --source-image <runs/...png> --prompt <text> --output-dir <runs/new> --confirm-live` runs the FLUX base qualification against that route's exact local settings (full, partial and empty masks plus a direct two-item micro-batch, each in an owned transient child) and writes `flux2-qualification.json`. It refuses a non-FLUX route and runs nothing without `--confirm-live`.
- `flux2-service-qualification --config <profile> --route-id <flux route> --base-report <runs/.../flux2-qualification.json> --output-dir <runs/new> --confirm-live` submits two independent callers through the in-process managed service, requires one coalesced two-request batch plus idle teardown, and writes `flux2-service-concurrency.json`. Reference-enabled and zero-reference routes need separate service reports because the service configuration hash differs.
- `flux2-http-qualification --config <profile> --route-id <flux route> --prompt <text> --seed-a <int> --seed-b <int> --confirm-live` needs the route's base and service reports to be bound and current. It starts the named service in an owned child, sends two concurrent multipart callers, and on a reference route also sends one request with exactly `reference_hard_limit` ordered references. It writes `flux2-http-qualification.json` to the route's configured `http_qualification.output_directory`, which must not already exist. After review, bind the path and SHA-256 to `http_evidence_path`/`http_evidence_sha256`.
- The retired `flux2-private-qualification`, `flux2-private-http-qualification`, `--confirm-private-evaluation` and `--acknowledge-license-ambiguity` forms were removed in R2 WP3 and fail as unknown arguments.
- `verify-replay --replay-manifest <runs/...json>` accepts only an `r1-verify-replay-v1` artifact. It re-imports the hash-bound reviewed planner plan and reviewed Luna visual-verification replay against project-local SOURCE/CANDIDATE files. It never starts Qwen, Luna, an editor or a cloud call.
- `knowledge-serve --project-root . --config configs/dev.yaml` runs the configured immutable knowledge store and curator API. The development command is loopback-only and loads no model or credential. Trusted-gateway profiles require deployment composition with an injected authorizer and fail startup through this standalone command; retrieval/bundle routes are advertised only with a real injected production adapter.
- `embedding-serve --project-root . --config configs/dev.yaml` runs the managed OpenAI-compatible `POST /v1/embeddings` service. Composition is model-free; the exact local Qwen snapshot loads only after an admitted request and unloads when its queue drains. External-embedding profiles reject this command instead of falling back.
- `embedding-bootstrap --project-root . --config configs/dev.yaml --download --use-hf-token` explicitly acquires and verifies the immutable Qwen3-Embedding snapshot through the project Python credential boundary. Omit both flags for offline verification; external profiles fail instead of acquiring a local model.
- `embedding-live-smoke --project-root . --config configs/dev.yaml --output-dir runs/<unique> --confirm-live` runs the explicit managed GPU gate. It requires a new project-local evidence directory and fails unless semantic pairs, compatible concurrency, configured-device activity, idle unload, close and CUDA memory release all pass.

Use `.venv\Scripts\python.exe -m image_correction` on Windows and `.venv/bin/python -m image_correction` on Linux. Every image/output argument must remain below `runs/`. External Qwen/SAM/editor profiles are consumed by application clients and do not run managed-local bootstrap/live-smoke commands.

## CPU default smoke command

Provide one documented entrypoint that validates configuration, paths, schemas, masks/coordinates, lifecycle, scheduling and adapter contracts on tiny fixtures within a CPU/time budget. Use only the active project virtualenv. No model download, paid call, long inference or training is allowed by default. Identify each test double and do not save mock images as genuine editor outputs.

## Full-pipeline editor GPU live smoke

The implemented composition accepts reviewed-plan support from actual SAM 3, routes to the exact selected managed/external editor and applies technical/visual/result gates. Managed Qwen, SAM and SDXL accept configured GPU IDs/count, one or multiple workers or supported backend sharding, batch/task limits, output directory, precision and timeout. No source edits are needed to move from one selected GPU to several.

Independent samples use a dynamic work queue. Report actual devices and completed tasks. A requested GPU mode cannot silently become a CPU mock. Missing prerequisites produce an explicit failure/skip reason with no false pass.

## Optional cloud live qualification

Gemini qualification is intentionally application-injected rather than exposed as a generic command that could spend calls accidentally. It requires an explicit reviewed 2–6 request subset, loads the ignored project-local credential only through the authorized Python adapter, executes the first two calls concurrently, preserves raw candidates and never retries. Two calls can serve as the instruction-only/soft-guide A/B pair. A failed report cannot advertise concurrency or image quality and does not certify the local editor.

Qwen, SAM and SDXL setup paths use offline verification, explicit network authorization, project-local staging and actionable failure semantics; no silent global-cache downloads.

## Training smoke, only if later requested

A training feature must include tiny CPU smoke training and configurable one/multi-GPU smoke training with DDP/FSDP or verified sharding where required. Do not create empty training scripts in this inference-only scope.

## Test reports

Each script must expose accurate help, use validated configuration, preserve process ownership, return meaningful exit status and emit machine-readable evidence distinguishing mock, replay, live, skipped and failed. See [the test plan](../tests/CPU_GPU_TEST_PLAN.md).
