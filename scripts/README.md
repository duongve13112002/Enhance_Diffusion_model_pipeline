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
- `python -m image_correction.sam3_parity --project-root . --config <profile> --fixture <runs/...png> --output-dir <runs/...>` compares cached and uncached feature paths using binary-mask IoU without persisting source bytes or masks.

Use `.venv\Scripts\python.exe -m image_correction` on Windows and `.venv/bin/python -m image_correction` on Linux. Every image/output argument must remain below `runs/`. External Qwen profiles are consumed by the application client and do not run local bootstrap/live-smoke commands.

The remaining commands below belong to later editor/end-to-end sprints; no fake pass-through implementations or claimed live results are included.

## CPU default smoke command

Provide one documented entrypoint that validates configuration, paths, schemas, masks/coordinates, lifecycle, scheduling and adapter contracts on tiny fixtures within a CPU/time budget. Use only the active project virtualenv. No model download, paid call, long inference or training is allowed by default. Identify each test double and do not save mock images as genuine editor outputs.

## Later full-pipeline editor GPU live smoke command

Provide a simple user-run entrypoint covering actual SAM 3 Transformers inference, original-size masks, optional real local editing, and artifacts/metadata. It must accept configured GPU IDs/count, automatic discovery where supported, one or multiple workers, model paths, batch/task limits, output directory, precision and timeout. No source edits should be needed to move from one GPU to multiple GPUs.

Independent samples use a dynamic work queue. Report actual devices and completed tasks. A requested GPU mode cannot silently become a CPU mock. Missing prerequisites produce an explicit failure/skip reason with no false pass.

## Optional cloud live smoke command

Require explicit Gemini authorization, bounded requests and a budget-conscious fixture. Load the ignored project-local Gemini credential only through the authorized Python adapter and preserve the raw response. Do not auto-retry an ambiguous timeout. This does not certify the local editor.

The Qwen setup path is implemented. Later SAM/editor setup must reuse the same offline verification, explicit network authorization, project-local staging and actionable failure semantics; no silent global-cache downloads.

## Training smoke, only if later requested

A training feature must include tiny CPU smoke training and configurable one/multi-GPU smoke training with DDP/FSDP or verified sharding where required. Do not create empty training scripts in this inference-only scope.

## Test reports

Each script must expose accurate help, use validated configuration, preserve process ownership, return meaningful exit status and emit machine-readable evidence distinguishing mock, replay, live, skipped and failed. See [the test plan](../tests/CPU_GPU_TEST_PLAN.md).
