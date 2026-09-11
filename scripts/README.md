# Required Script Deliverables for the Coding Agent

The installed `image-correction` console entrypoint and `python -m image_correction` currently provide two read-only Sprint 1 commands:

- `doctor --project-root . --config configs/dev.yaml` validates the project environment/configured paths without reading credentials or loading models.
- `service-info` returns the truthful unconfigured orchestrator contract with no claimed model, capability or quality evidence.

The remaining commands below are future deliverables; no fake pass-through implementations or claimed live results are included.

## CPU default smoke command

Provide one documented entrypoint that validates configuration, paths, schemas, masks/coordinates, lifecycle, scheduling and adapter contracts on tiny fixtures within a CPU/time budget. Use only the active project virtualenv. No model download, paid call, long inference or training is allowed by default. Identify each test double and do not save mock images as genuine editor outputs.

## GPU live smoke command

Provide a simple user-run entrypoint covering actual SAM 3 Transformers inference, original-size masks, optional real local editing, and artifacts/metadata. It must accept configured GPU IDs/count, automatic discovery where supported, one or multiple workers, model paths, batch/task limits, output directory, precision and timeout. No source edits should be needed to move from one GPU to multiple GPUs.

Independent samples use a dynamic work queue. Report actual devices and completed tasks. A requested GPU mode cannot silently become a CPU mock. Missing prerequisites produce an explicit failure/skip reason with no false pass.

## Optional cloud live smoke command

Require explicit Gemini authorization, bounded requests and a budget-conscious fixture. Load the ignored project-local Gemini credential only through the authorized Python adapter and preserve the raw response. Do not auto-retry an ambiguous timeout. This does not certify the local editor.

## Model setup command

When the selected adapters support downloading, provide a command that resolves configured per-model paths or project defaults, checks access, and downloads supported artifacts only into approved project paths/caches. It must support offline validation and actionable missing-file errors. No silent global-cache downloads.

## Training smoke, only if later requested

A training feature must include tiny CPU smoke training and configurable one/multi-GPU smoke training with DDP/FSDP or verified sharding where required. Do not create empty training scripts in this inference-only scope.

## Test reports

Each script must expose accurate help, use validated configuration, preserve process ownership, return meaningful exit status and emit machine-readable evidence distinguishing mock, replay, live, skipped and failed. See [the test plan](../tests/CPU_GPU_TEST_PLAN.md).
