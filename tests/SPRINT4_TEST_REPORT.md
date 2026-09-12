# Sprint 4 Test Report

Date: 2026-09-12. Status: delivered; local acceptance, independent review and enforced Windows/Ubuntu CI passed. Evidence categories remain separate.

## Scope

This report covers the Sprint 4 provider-neutral editor contract, Gemini Flash Lite adapter, SDXL Inpainting managed/external service, reviewed-plan support assembly, one-round correction composition/API, technical and visual verification, result gating, C01-C14 evaluation, concurrency and lifecycle behavior. It does not cover embeddings, Linux/H200 live inference, physical multi-GPU execution or production throughput.

## Environment

- Windows 11, Python 3.12.10, project-owned `.venv`.
- NVIDIA GeForce RTX 5070 Laptop GPU, 8,151 MiB board memory reported during live evidence.
- Torch 2.14.0+cu130, Transformers 5.17.0, Google GenAI 2.23.0, Diffusers 0.40.0 and Accelerate 1.15.0.
- Exact local editor: `diffusers/stable-diffusion-xl-1.0-inpainting-0.1` revision `115134f363124c53c7d878647567d04daf26e41e`.
- Every cache, temporary tree, model, wheel, raw candidate and run report remained under the project root. Credential contents were not inspected or recorded.

## CPU contract and integration evidence

- Complete suite: 1018 passed, 3 platform skips and 85.03% branch-aware coverage in 43.84 seconds. The threshold remains 85%; no source module was omitted to obtain the result.
- Ruff check/format, Flake8, strict mypy across 61 source modules, compileall and `pip check` pass.
- Focused composition/Gemini/support/API set: 63 passed.
- Focused configuration/Qwen/SAM/editor multi-device service set: 114 passed.
- The correction composition tests execute reviewed support through the SAM seam, editor route, real deterministic technical verifier, visual verifier and result gate. A separate ASGI test executes a composed no-op through the reviewed correction endpoint.
- Simulated one-device tests prove compatible micro-batching. Simulated 2/4-worker editor tests and a two-worker SAM test prove overlapping batches and use every configured slot. These are CPU scheduler tests, not physical multi-GPU evidence.
- One penultimate full run exposed a concurrency timing failure and one later run exposed a real Windows `ctypes` resource-sampler race. The shared Windows memory-counter structure now has one module-level identity, and the scheduler fixture starts callers deterministically. The eight-thread RSS regression, scheduler failure propagation and SAM leaking-worker path passed ten repeated rounds (30 tests) with unhandled-thread warnings treated as errors.
- Independent release review found no remaining P0/P1 blocker after repairing atomic one-shot correction bindings, bounded exception cleanup, Qwen replica selection, no-op provenance validation, job-scoped replay identity, trusted replay provenance and visual `not_applicable` propagation.
- After the complete pass, the final formatting-only cleanup retained a 10-test focused pass. A later attempt to repeat the complete local suite stopped during collection because Windows Smart App Control blocked the unchanged CUDA Torch `c10_cuda.dll`; this is recorded as a host-policy block rather than a test failure. Fresh clean Windows/Ubuntu CPU CI remains the cross-platform release gate.
- First Sprint 4 Actions run `34705053989` passed dependency installation, Flake8, Ruff and mypy on both operating systems, then exposed three clean-run fixture defects: strict-live evaluation tests depended on ignored development images, an editor child cold-start allowance was only one second, and a test virtualenv helper created only the Windows interpreter layout. Tests now generate exact synthetic PNG assets below their isolated project root, use a five-second normal child fixture while preserving the explicit 0.3-second hang deadline, and select the virtualenv executable layout by platform. The focused remediation set passes 32 tests; a fresh matrix rerun remains required.
- Rerun `34705507553` passed every Ubuntu step with 1,016 tests and five platform skips. Windows passed install/lint/mypy and 1,019 tests with one platform skip, but one isolated import-safety subprocess exceeded its test-only ten-second allowance under full runner load. Its production assertion remained unexecuted rather than failed. The test retains a finite bound raised to 30 seconds; no service deadline or runtime timeout changed.
- Run `34705819900` passed 1,020 Windows tests with one skip at 85.01% and passed 1,016 Ubuntu tests with five skips. Ubuntu reported 84.95%, but the workflow had not passed pytest-cov an explicit failure threshold, so that job was false-green despite the report. The workflow now enforces `--cov-fail-under=85`, and two platform-neutral pipeline regressions cover cross-candidate evidence, unverified final decisions, redacted stage exceptions, invalid editor outputs and response-identity mismatches. The focused pipeline set passes 31 tests with 95% module coverage; only a fresh enforced matrix can close the gate.
- Enforced release run `34706328867` passed all Windows and Ubuntu steps. Windows: 1,022 passed, one platform skip and 85.08% coverage. Ubuntu: 1,018 passed, five platform skips and 85.02% coverage. Both values exceeded the explicit CLI threshold; install, Flake8, Ruff, strict mypy, compileall and byte-identical AGENTS/CLAUDE checks also passed.

## SDXL Windows GPU evidence

Immutable base report: `runs/sprint4-sdxl-live/qualification-v4/sdxl-editor-qualification.json` with SHA-256 `4126e5749ad464f09fecc554d80ec12247c18e05bf2603dcaaf779c825449685`.

- Five raw candidates: empty mask, full mask, partial mask and one exact two-item adapter batch.
- Source canvas: 1,024 by 1,536.
- Peak board allocation: 7,254 MiB of 8,151 MiB; baseline and post-run observation: 0 MiB.
- All transient compute children exited and were reaped.
- Empty-mask mean absolute error: 4.038276. Full-mask: 31.181216.
- Partial: overall 7.095840, inside 18.445002, outside 3.312786.
- Batch A: overall 7.425537, inside 18.244066, outside 3.819361.
- Batch B: overall 8.401986, inside 24.003296, outside 3.201549.
- Visual inspection observed noticeable face changes. The report proves runtime identity, raw output, mask polarity/geometry, batching and lifecycle, not naturalness or pixel-exact preservation.

Immutable service report: `runs/sprint4-sdxl-live/service-concurrency-v2/sdxl-editor-service-concurrency.json` with SHA-256 `f9fd6f5ec2f15335bf9abdfb3cb9d4686122b4ca8afefce368bfad0361676ce7`.

- Two independent service submissions were coalesced into one exact two-item batch.
- Four requests were admitted, three completed and zero were rejected by the scheduler.
- Invalid pre-admission input and one queued deadline were isolated from valid siblings.
- Two compute generations exited and were reaped; the worker stopped and board use returned to 0 MiB.
- Only the exact combination of base and service reports advertises `MICRO_BATCH` capacity two. Base evidence alone remains capacity one.

## Qwen-first C01-C14 evidence

The successful run is `runs/sprint4-evaluation/qwen-live-20260912-02/`.

- One managed service generation handled fourteen first-choice Qwen calls with at most two concurrent requests.
- Nine results were structurally valid and five failed through truncation or strict response validation.
- No result covered the complete trusted mandatory expectation ledger; only C08 selected the expected safe route.
- All fourteen cases therefore met the predeclared Luna-simulation eligibility boundary.
- The managed server stopped after its final lease and observed board allocation returned to 0 MiB.

## Luna simulation evidence

- A single persistent GPT-5.6 Luna Codex subagent received a sanitized bundle without expected routes, expected requirement statuses or applicability answers.
- The v3 create-only artifacts are 14/14 context-valid V06 payloads. Hidden PM scoring accepted only C08 as complete and route-safe; all other cases omitted or misclassified at least one mandatory obligation.
- One final answer-key-blind semantic self-review produced 14/14 context-valid v4 payloads but accepted only C09 against the hidden completeness/route ledger; C08 regressed. No Luna edit route passed the semantic gate.
- No Luna result is a runtime-service capability. Unreviewed artifacts cannot invoke an editor, and repeated repair was stopped instead of tuning the simulation to hidden answers.
- PM froze only the accepted C08 v3 and C09 v4 plans for safe-flow execution. Production composition returned C08 `no_op` at the plan stage and C09 `needs_review` at the plan stage, with no editor result or call in either path.

## Gemini evidence

- Adapter and qualification harness: implemented and CPU-tested with fake transport only.
- The harness accepts a reviewed 2–6-call subset, starts the first two calls concurrently, optionally binds an instruction-only/soft-guide A/B pair and records cumulative logical-call budget. It does not resubmit at the application layer. Later exact SDK inspection in N009 found that transport retry attempts were not instrumented and the configured value can translate to one internal retry.
- The first attempt stopped before SDK-client creation because the Windows secret ACL inherited broad read principals; it used zero calls. The exact file ACL was restricted without inspecting its contents.
- The second create-only run executed exactly two concurrent logical A/B calls. Provider intervals overlapped by 1.797 seconds and both clients closed, but both returned the bounded `gemini_request_failed` outcome with no candidate. No third application call occurred. N009 later established that the report did not capture SDK-internal HTTP attempts, so it cannot certify zero transport retries. This failed report does not mint Gemini concurrency or quality capability.

## Not run and limitations

- Physical multi-GPU execution: not run because the available machine has one GPU.
- Linux/H200 local-editor, Qwen, SAM and teardown evidence: not run.
- External HTTPS services: contract-tested without calling a remote deployment.
- Embedding/retrieval service: not implemented in Sprint 4.
- Autonomous C01-C14 correction quality: not passed; planner semantic coverage prevents unsafe editor execution.
- A passing automated result is not an absolute correctness certificate and requires production threshold calibration plus human review.
- The correction API has no built-in authentication and must remain behind an authenticated internal gateway. Direct use of the immutable SDXL adapter core does not apply the service ingress pixel budget; production callers must use the guarded service boundary.
