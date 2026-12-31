> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Sprint 6 Live Managed Embedding Qualification

## Task brief

- **Task name:** S6 live Qwen3 embedding bootstrap and Windows qualification
- **Responsible role:** PM / AI Engineer
- **Objective:** Acquire the exact pinned Qwen3-Embedding-0.6B snapshot into project-owned storage, verify every manifest entry, and produce truthful live RTX 5070 quality, overlap, resource and unload evidence.
- **Current status:** `DONE`; exact snapshot acquisition and bounded Windows GPU qualification pass.
- **What was already done:** The managed/external OpenAI-compatible contracts, pinned artifact manifest, Transformers backend, scheduler, service, resource envelope and CPU tests exist. They do not prove model quality or live GPU behavior.
- **Scope and affected files:** `qwen_embedding_artifacts.py`, `cli.py`, a bounded live qualification module, tests, docs, status, configuration audit and ignored `models/`/`runs/` outputs.
- **Expected output:** Explicit `embedding-bootstrap` and `embedding-live-smoke` commands, exact offline verification after acquisition, bilingual/multi-format semantic checks, concurrent request overlap or compatible microbatch evidence, measured RAM/VRAM metadata, unload evidence and no resident owned process.
- **Acceptance criteria:** Exact repository/revision/files/hashes; project-local cache/temp/model/output paths; credential loaded only by project Python when explicitly requested; no secret output; at least two concurrent requests; finite vectors of configured dimension; semantic positive scores beat hard negatives in the bounded fixture; backend/service close and GPU release are reported; failed evidence remains failed.
- **Constraints and security cautions:** Never open `.secrets`; never use global caches, system Python or implicit downloads; no production-quality claim from HTTP 200, mocks or model-card claims; do not auto-activate corpus records; stop all processes and release model resources after the run.
- **What must not be repeated:** Do not count the existing fake external loopback or CPU scheduler tests as live model qualification. Do not download a mutable revision or silently substitute a model/provider/device.

### Configuration impact

- Existing sources of truth remain `model_setup.download_missing`, `model_setup.allow_network`, `model_setup.hf_token_file`, `paths.knowledge_embedding_snapshot`, `paths.knowledge_embedding_cache`, `paths.knowledge_embedding_temp`, the complete `knowledge.embedding.*` block and `knowledge.embedding_service.*`.
- Bootstrap adds no hidden download default: network and credential access require both profile permission and explicit CLI flags.
- Live qualification inputs and output directory are explicit CLI values validated below the project root. Model identity, device, dtype, dimensions, RAM/VRAM, batch/concurrency, queue, deadlines and lifecycle are consumed from the selected profile.
- The approved repository, immutable revision, manifest digest and wire route are artifact/protocol constants, not deployment choices.

## Completion report

- **Work completed:** Added explicit offline/authorized acquisition, exact relocated-manifest verification and a bounded managed live-smoke command. The live runner proves configured-device activity, compatible concurrency, four semantic positive/hard-negative cases, idle unload, service close and CUDA release.
- **Result and evidence:** Exact revision `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3` was acquired into the configured project-local snapshot and verified. Current-schema qualification v9 at `runs/sprint6-qwen-embedding-live/qualification-v9/embedding-live-smoke-v3.json` passed on Windows 11 with NVIDIA driver 616.92 and the RTX 5070 Laptop GPU. Two independent query requests occupied one compatible microbatch, all four semantic pairs passed, peak allocated/reserved CUDA memory was 1,255,118,848/1,285,554,176 bytes, and both returned to zero. Process RSS moved from 644,104,192 bytes at baseline to 13,479,936 bytes after close, within the configured 67,108,864-byte tolerance; worker count was zero. Evidence binds current implementation SHA-256 `95d01a77fc887fff88e90ae15ed53f753c35b1a5198b6dd79489391f5f9c97a4`; evidence-file SHA-256 is `bff85f3251f41497fd9ccfd24af7ba26da3e9816c52c81f26f782d8480654c8e`.
- **Important changes and reasons:** Float16 hidden states are normalized in float32 because the first live attempt exposed insufficient unit-norm precision. Each per-device backend owns one execution thread and clears the pinned PyTorch cuBLAS workspace on that same thread before allocator cleanup. Failed and cancelled startup/close paths retain physical ownership, report cleanup failures, shut down the executor, and release the Windows physical working set. The v2 evidence contract counts requests rather than inputs, requires both allocated and reserved CUDA growth, records actual driver/runtime and host-memory data, and uses no-clobber durable publication.
- **Problems, risks and remaining work:** This four-case smoke is not the 400-record benchmark and does not establish Recall@20, all-mandatory-covered@20, Linux/H200, physical multi-GPU or external HTTPS compatibility. Earlier v1-v8 evidence is retained as failed or superseded evidence and is not relabelled as pass. Windows working-set release proves the measured physical RSS gate; it does not claim that every allocator's private committed address space is returned to the operating system.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Network acquisition permission | `model_setup.download_missing`, `.allow_network`; CLI `--download` | Both profile permission and explicit CLI flag required | `configs/dev.yaml` | Missing permission and omitted download flag tests | Configurable |
| Opaque Hugging Face credential | `model_setup.hf_token_file`; CLI `--use-hf-token` | Project-contained ignored path loaded only by `SecretLoader` | `configs/dev.yaml` | Flag without download and dummy-loader tests | Configurable / security-bound |
| Exact model identity and destination | `knowledge.embedding.model`, `.revision`, `.snapshot_path`; artifact manifest | Exact repository/revision/allowlist/sizes/hashes; runtime remains offline | `configs/dev.yaml` | Wrong identity, missing/extra/link/hash failures | Configurable / artifact-bound |
| Live device/topology and numerical runtime | `knowledge.embedding.device_ids`, `.worker_count`, `.dtype`, `.attention_implementation`, `.dimensions` | Existing schema and exact backend checks; every configured CUDA device must show activity | `configs/dev.yaml` | No-GPU-activity negative test; float16-to-float32 normalization regression | Configurable; float32 normalization is numerical safety-bound |
| Batch, concurrency and lifecycle | `max_batch_inputs`, `max_concurrent_requests`, `batch_window_seconds`, `idle_timeout_seconds`, close deadlines, `unload_when_idle` | Existing scheduler bounds; two callers must share a batch or overlap; worker count and CUDA allocation must return to baseline; cleanup errors poison the service | `configs/dev.yaml` | Fake request-count/microbatch/idle tests, repeated-cancellation and partial-load/cleanup-failure regressions, and live v8 | Configurable; one owned thread/device and non-abandonable cleanup are lifecycle-bound |
| RAM/VRAM admission and evidence output | `max_ram_bytes`, `idle_ram_tolerance_bytes`, `max_vram_bytes_per_worker`, `resource_probe_timeout_seconds`; CLI `--output-dir`, `--confirm-live` | Existing resource envelope; RSS must return within tolerance; both allocated and reserved CUDA peaks must grow then return to baseline; actual driver/runtime and implementation hash are recorded; no-clobber output below `runs/` requires explicit confirmation | `configs/dev.yaml` | Resource/RSS/GPU/currentness failures, driver parser, two-writer no-clobber, output escape/existing-path and no-confirm tests; live v8 | Configurable / safety-bound; implementation/source set is evidence-bound |
| Semantic smoke fixture | Four query/positive/hard-negative pairs; `positive > hard negative` | Fixed bounded evaluation contract recorded in evidence | Live-smoke module | All four must pass; no score margin or corpus metric is inferred | Evaluation-bound literal |

## Handoff

- **Current status:** `DONE` for exact acquisition and bounded Windows qualification; Sprint 6 remains `TESTING` for corpus-level gates.
- **What was already done:** Pinned artifact, CPU contracts, actual two-request microbatch, live GPU activity, semantic pairs, measured RSS/VRAM release and zero-worker/process evidence pass in current schema v3.
- **What the next agent must do:** Build and human-review the 400-record corpus, run the declared retrieval benchmark, then qualify external and target-host deployments separately.
- **What must not be repeated:** Do not present the four-case smoke as Recall@20 evidence or infer Linux, multi-GPU or external-provider behavior from Windows.
