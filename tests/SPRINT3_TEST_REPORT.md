# Sprint 3 SAM 3 Test Report

Date: 2026-09-12. State at this report: `READY TO RELEASE`; local Windows gates and independent review pass, while the cross-platform typing hotfix rerun is pending.

## Implemented scope

- Strict SAM request/response, query, candidate, mask and provenance contracts.
- Original-canvas geometry, binary PNG validation, candidate selection, host intersection, trusted placement/global support and protected-region conflict handling.
- Real `Sam3Model`/`Sam3Processor` adapter with text, positive/negative box and combined prompts, official instance postprocessing, device/dtype handling and configurable cached vision features.
- Provider-neutral external HTTPS multipart client and interoperable ASGI endpoint with authorization before reads, bounded upload admission, one upload-to-inference deadline, redacted failures and non-serial endpoint execution.
- Bounded compatible micro-batching, queue/backpressure/deadlines and multi-worker scheduling.
- Transient process-backed managed inference with bounded framed JSON IPC, project-local offline environment, Windows Job Object ownership, Linux parent-death/process-group implementation and finite stop/kill/reap escalation.
- Construction-time aggregate response budgeting that converts one raw mask at a time and returns an explicit whole-query `resource_limited` outcome instead of a partial candidate set or oversized worker frame.
- Qwen shared service leases, 2–16 llama.cpp parallel slots and explicit live concurrency gate.

## Exact environment and artifacts

- Python 3.12.10 in the shared project `.venv`; system/user site-packages remain disabled.
- Windows 11, NVIDIA GeForce RTX 5070 Laptop GPU, driver 616.92, 8,151 MiB reported board memory.
- `torch==2.14.0+cu130`, `torchvision==0.29.0+cu130`, `transformers==5.17.0`, `safetensors==0.8.0`, `Pillow==12.3.0`.
- `facebook/sam3` revision `3c879f39826c281e95690f02c7821c4de09afae7`; manifest digest `44bf04805d21af7f7517150c84711a6b69b7618880493c325b8c594850a2f06c`.
- The project-local snapshot contains the 10 pinned Transformers files plus its generated manifest. Native `sam3.pt` was not downloaded.
- The ignored Windows SAM wheelhouse contains 52 files and 2,055,797,360 bytes. The installed snapshot occupies 3,445,031,561 bytes including its project manifest. Linux wheels and H200 live behavior are not inferred from these Windows files.
- Clean Windows/Linux CPU CI installs `torch==2.14.0+cpu` from the dedicated official CPU index through `requirements-sam3-cpu-ci.txt`; CUDA Torch and TorchVision remain outside that test-only profile.
- Managed SAM accepts at most 16,777,216 source pixels by default. The API parent validates lazy container headers and bounded EXIF orientation metadata without decoding/copying pixels; full decode remains transient-child work.
- The gated Hugging Face credential was loaded only through project Python for the authorized acquisition and was never displayed, searched, hashed, staged or persisted elsewhere. Final offline verification required no credential. Gemini was not called.

## CPU, contract and static evidence

- Final full suite: **572 passed, 2 expected platform skips**, **85.48% branch-aware coverage** with the unchanged 85% gate.
- Ruff check and format check: passed.
- Flake8: passed.
- Compileall: passed.
- `pip check`: passed.
- Strict mypy: passed across all 36 source modules on native Windows and with `--platform linux`.
- Upload regressions cover simultaneous slow-client backpressure, stalled-stream timeout, disconnect recovery, remaining-budget propagation and a bounded inference wait without admission leaks.
- Response regressions prove that whole mask collections are not converted to Python lists, retained PNG/base64 data stays within budget, full query outcomes replace partial prefixes and every emitted result fits the configured frame.
- Compressed-image regressions prove lazy header validation never calls pixel load/copy/transpose, enforce the configured pixel cap, preserve EXIF orientation 5–8 dimensions, reject malformed EXIF/decompression-bomb inputs and keep the event loop responsive inside the request deadline.
- Windows real-child tests covered Job Object assignment/enumeration/kill-on-close, a touched 32 MiB allocation, graceful exit/reaping, hung compute/shutdown escalation, crash/OOM/corrupt IPC, recovery, cleanup-handle retention and close/start races.
- Linux ownership and path branches have CPU doubles and will run in Ubuntu CI; this is not Linux/H200 live evidence.

## CI typing remediation

- The first Sprint 3 Windows/Ubuntu matrix reached strict mypy but failed before tests because the intentionally lightweight CPU profile omits optional `transformers`. Ubuntu also rejected direct references to Windows-only `ctypes.get_last_error` and `subprocess.CREATE_NO_WINDOW`, and could not infer the platform-gated `WindowsJob` fields.
- The remediation permits only a missing top-level `transformers` import in mypy; installed Transformers types continue to be checked. Windows-only APIs now use explicit capability lookup. A missing hidden-window flag fails closed on Windows, preserving the requirement that managed children remain hidden; Linux uses zero creation flags. Missing Windows last-error support reports a generic ownership-enumeration failure rather than guessing an error code.
- Local post-fix evidence: focused SAM adapter/process/ownership tests, strict mypy across 36 source modules, Ruff check/format and Flake8 passed. No live model or GPU evidence was rerun. The delivery owner must observe the matrix rerun before treating this as cross-platform CI proof.

## CI test and NumPy remediation

- Actions run `34690562687` passed mypy on both platforms, then exposed two test issues: Ubuntu could not add a synthetic Windows-only `CREATE_NO_WINDOW` attribute without `raising=False`; Windows occasionally exhausted a 0.05-second fixture deadline before the stalled-upload test's recovery request completed. The latter was timing slack in the test fixture, not a production deadline change.
- The portability fixture now explicitly creates the synthetic attribute. The isolated stalled-upload service uses a 0.5-second finite deadline and a one-second outer bound, while its recovery assertion includes response detail. Twelve consecutive local stalled-upload invocations passed.
- `requirements-dev.txt` now pins `numpy==2.5.3`, so the CPU adapter test environment can initialize Torch without the observed missing-NumPy warning. It is installed through normal PyPI after the workflow's dedicated Torch CPU index; the Sprint 2 foundation `requirements.lock` remains unchanged by this later CI-only test dependency.
- Final local rerun: 572 passed, 2 expected platform skips, 85.48% branch-aware coverage in 25.07 seconds. Ruff check/format, Flake8, strict mypy, compileall and `pip check` passed. A new matrix run remains required to establish cross-platform CI and warning evidence.

## Windows/RTX 5070 live evidence

### Final process-isolated SAM smoke

Command: `python -m image_correction sam3-live-smoke` with the generated project-local fixture matrix and the managed development profile.

- Text red mugs: detected 2 candidates.
- Positive-box saucepan: detected 2 candidates.
- Text plus negative oven-handle box: detected 2 cooking-pot candidates.
- Multi-instance red mugs: detected 2 candidates.
- Car in empty meadow: `not_detected`, 0 candidates.
- Partially occluded orange cat: detected 1 candidate.
- Two compatible simultaneous calls: completed in one backend batch of size 2.
- Total wall time: 76.469 seconds; compatible pair: 11.094 seconds.
- Continuous 200 ms monitor: 229 samples and clean monitor-thread exit.
- Peak parent RSS: 65,081,344 bytes; peak compute-child RSS: 3,768,426,496 bytes; peak combined RSS: 3,826,823,168 bytes.
- Peak board VRAM: 2,994 MiB.
- Seven compute generations started; all seven exited with code 0 and were reaped. No escalation was needed in the success run.
- After close: scheduler active/queue/worker counts were zero, compute-child count/RSS were zero, parent RSS was 61,001,728 bytes, board memory returned to the observed 0 MiB baseline, and no SAM worker or llama-server process remained.

### Cached/uncached parity

- Identical red-mug and blue-bowl queries produced exact statuses, candidate counts, pixel boxes and BF16 scores.
- Mask PNG hashes differed because the two numerical paths changed a small number of thresholded pixels. Direct binary comparison produced minimum IoU **0.999703**, above the documented 0.999 parity gate.
- Cached 27.583 seconds and uncached 5.495 seconds include different cold-start order effects and are not accepted as a performance comparison.
- Both direct parity processes unloaded and exited; board memory returned to 0 MiB.

### Qwen multi-request concurrency

- llama.cpp ran with two parallel slots and one shared reference-counted supervisor.
- Both request leases were active; image-bearing request lifetimes overlapped by 4.659 seconds.
- Concurrent wall time was 4.738 seconds versus 9.349 seconds summed call duration.
- Responses retained distinct request ownership and hashes. The server stopped only after the last lease and board memory returned to 0 MiB.
- This proves concurrent in-flight backend slots, not simultaneous CUDA-kernel execution.

## Corrected failed attempts

- The first SAM functional run passed semantic cases but sampled only after inference and used in-process logical unload. An independent review rejected its lifecycle claim because roughly 3.85 GB RSS remained until CLI exit. Transient compute children and continuous sampling replaced that design.
- The first cached/uncached comparison failed exact PNG-hash equality while boxes/scores matched. The gate was corrected to direct binary IoU with hashes retained as diagnostics; the rerun passed at 0.999703.
- The first Qwen concurrency run hit a 30-second startup barrier before either lease became active. Startup/request/join bounds were separated and derived from validated configuration; the rerun passed.
- One full-suite run exposed stale project-local test-directory reuse in a concurrent bootstrap test. Per-test unique project-local directories fixed the isolation issue; the complete rerun passed.

## Remaining limits

- Actions run `34689874418` confirmed the Node 24 action migration without the prior deprecation warning, but both matrix jobs stopped at the now-remediated strict-mypy gaps before tests. The Windows/Ubuntu hotfix rerun is pending.
- Linux/H200 artifact resolution, native ownership behavior, model inference, performance and teardown are not live-run.
- External SAM and Qwen transports are contract-tested but no remote deployment was called.
- SAM masks were validated structurally and against the generated cases; broad human-rated boundary quality/IoU datasets are not part of this sprint.
- Embeddings, Gemini/local editing, edited-image verification and end-to-end correction remain later sprints.
