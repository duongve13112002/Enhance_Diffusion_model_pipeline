# CPU-Bounded Testing and GPU Smoke Plan

## Measuring CPU CI (1038, R-267)

Both phases of each shard load `-p scripts.ci_file_timing`. Filter the job log for
`CI_FILE_TIMING_V1`. File rows sum setup, call and teardown durations from pytest reports.
Parallel workers overlap. Use the job test-step duration for wall time, keep the operating
systems separate and check the summary for omissions before estimating shard loads. The
serial lifecycle phase still runs on the controller. No timing changes a test result.

The automatic reference reader inventory reuses immutable per-file counts inside each
pytest worker. A changed file is parsed again and replaces its original contribution
before assertions run. Never reuse a mutable tree, a verdict or a previous run's cache.

## Plural support preview operator commands (decision 142)

WP8 sequence: `plan`, `fork`, **`support-preview`**, inspect the frozen masks/envelope and author a v3 decision, `execute`, `candidate-review`. Preview issues decision requests after durable support exists; unforked/non-generation rows are skipped, with dynamically contiguous phase receipts. It debits no generation, starts no editor and integrity-checks reruns.

```powershell
.\.venv\Scripts\python.exe -m image_correction correction-support-preview --project-root . --config configs/evaluation/<single-route>.local.yaml --preview-request runs/<run>/support-preview-request.json --confirm-support-preview
```

The bounded request is `correction-support-preview-request-v1` with `job_id`, authenticated `actor_id`, `expected_job_etag` and `expected_bundle_sha256`. API equivalent: `POST /v1/correction/jobs/{job_id}/support-preview`, using existing service authentication. The response names the immutable artifact ID/digest and POSIX project-relative bundle path; retrieve it through the existing job artifact route. Canonical JSON contains actual mask/overlay PNG bytes as base64. WP8 materializes overlays as PNG files and includes candidate identities, response digest and envelope digest/area/bounds in decision requests. v3 approvals bind the exact region candidate set and approved envelope digest; legacy schemas refuse these fields.

CPU delta tests use tiny synthetic images and labelled SAM/HTTP/process doubles, plus derandomized Hypothesis properties and focused mutations. They do not qualify SAM inference or edited-image quality. The [GPU smoke procedure](../docs/gpu-execution.md#sam-support-preview-before-plural-generation) requires fresh config/evidence binding; never rebind historical WP8 artifacts to this code.

## WP8 editor comparison operator run

The [CLI](../scripts/wp8_editor_comparison.py) implements the commands below. **These commands ran live on Windows in `wp8-final-e`** (record: [phase E](../tasks/archive/closed-20261231/R2_FINAL_GPU_PHASE_E_TASK.md)); `select-dilation` ran before primary scores there, so dilation is `not_run`. The reduced rerun `wp8-final-q` repeated them for SDXL and Qwen-Image-2.1 ([Qwen rerun record](../tasks/archive/closed-20261231/R2_QWEN_RERUN_TASK.md)). `import-baseline` was run in neither (no task record uses it; the example profile's `step_baseline_policy` is `first_generation_calibrates`). Linux live and quality/performance claims are not established by CPU/source acceptance. Prepare approved project-local fixtures and current qualified single-route profiles before using an ignored copy of [wp8.example.yaml](../configs/evaluation/wp8.example.yaml); numeric budgets remain PM proposals. The CLI requires `--project-root` to equal its checkout and imports from that checkout's `src`. Use the canonical project interpreter read-only in a worktree; set `PYTHONPATH` to its `src`, disable user-site/bytecode writes and redirect temp/cache paths inside the checkout. On Linux select the corresponding approved project interpreter and use the same CLI arguments.

PowerShell setup (also `not_run` for live evaluation):

```powershell
$wp8Root = (Get-Location).Path
$wp8Python = Join-Path $wp8Root '.venv\Scripts\python.exe'
$env:PYTHONPATH = Join-Path $wp8Root 'src'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$wp8Temp = Join-Path $wp8Root '.tmp/wp8-operator'
New-Item -ItemType Directory -Force -Path $wp8Temp | Out-Null
$env:TMP = $wp8Temp
$env:TEMP = $wp8Temp
$env:TMPDIR = $wp8Temp
$env:XDG_CACHE_HOME = Join-Path $wp8Temp 'cache'
$env:HF_HOME = Join-Path $wp8Temp 'huggingface'
$env:TORCH_HOME = Join-Path $wp8Temp 'torch'
$wp8Run = 'runs/r2-editor-comparison/<new-run-id>'
```

Run one command at a time and inspect its receipt; this is not an unattended batch script. `prepare` refuses an existing run root and checks fixture bytes and generated-profile evidence/composition. `run-phase` requires `--confirm-live`; only `execute` accepts `--family` (`sdxl`, `flux2_klein`, `qwen_image_2_1`). Reviewer-authored fork packets and plan/candidate decisions must be supplied through the frozen run's review requests before advancing; inspect the support preview before authoring the v3 plan decision. The harness does not manufacture approvals. All five live phases below ran live on Windows in `wp8-final-e` and, for SDXL and Qwen-Image-2.1, in `wp8-final-q`; Linux live is `not_run`.

Decision 142 review requests additionally advertise `allowed_ledger_sources` and `packet_schema_version`. Proven untrusted/missing-ledger Qwen failures offer v2 ledger replacement; a trusted ledger with no plan offers v1 plan-only simulation; receipt-bound parents retain Qwen/reviewer plan sources and no ledger replacement. Unproven or non-planner failures advertise no source and receive no fork request. Follow the [reviewed ledger procedure](../docs/upstream-integration.md#reviewed-ledger-replacement-decision-142), derive the application-owned requirement IDs, and supply both the reviewed proposal and its reconciled plan. Existing frozen run bytes are immutable: source/harness changes require current qualification and a new freeze. Do not patch the old WP8 run, copy its receipt to a new ledger, or infer candidate quality from successful import.

```powershell
& $wp8Python scripts/wp8_editor_comparison.py prepare --project-root $wp8Root --evaluation-profile configs/evaluation/wp8.local.yaml --run-id wp8-final
& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root $wp8Run --phase plan --confirm-live
& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root $wp8Run --phase fork --confirm-live
& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root $wp8Run --phase support-preview --confirm-live
& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root $wp8Run --phase execute --family sdxl --confirm-live
& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root $wp8Run --phase execute --family flux2_klein --confirm-live
& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root $wp8Run --phase candidate-review --confirm-live
& $wp8Python scripts/wp8_editor_comparison.py ground --project-root $wp8Root --run-root $wp8Run
```

If `step_baseline_policy` is `imported_only`, import a verified source calibration report before execute using the baseline-import v2 envelope; its source path/digest and complete current identity must resolve, and timings are derived from that source. Import primary scores before `select-dilation`, then handle the new widths' reviewed forks, support previews, execute and candidate review using the same live commands. Widths 2/4 are new generations, never same-raw feather variants. Eligible W rows close as `reference_dilation_unsupported`; native selection remains independent. Approved interaction envelopes refuse extra composite dilation. `import-scores`, `select-dilation` and `seal-families` ran in `wp8-final-e` and `wp8-final-q`; `import-baseline` was not run. Both runs froze an empty dilation selection (`wp8-final-e` ran `select-dilation` before the primary scores and it cannot be redone; the `wp8-final-q` profile disables dilation), so the width 2 and 4 generations are `not_run`:

```powershell
& $wp8Python scripts/wp8_editor_comparison.py import-baseline --project-root $wp8Root --run-root $wp8Run --baseline-file runs/wp8-inputs/baseline-import.json
& $wp8Python scripts/wp8_editor_comparison.py import-scores --project-root $wp8Root --run-root $wp8Run --score-file runs/wp8-inputs/primary-scores.json
& $wp8Python scripts/wp8_editor_comparison.py select-dilation --project-root $wp8Root --run-root $wp8Run
& $wp8Python scripts/wp8_editor_comparison.py seal-families --project-root $wp8Root --run-root $wp8Run
```

Default `defer_stale` executes no Qwen editor calls. Only an independently approved decision-131 include profile permits the following after the base-family seal. Admission checks fresh exact qualification and matching planning identity; refusal closes its rows `not_run` without changing SDXL/FLUX. These commands ran in `wp8-final-e` (admitted on the zero-reference report; one candidate was generated) and in `wp8-final-q`:

```powershell
& $wp8Python scripts/wp8_editor_comparison.py admit-qwen --project-root $wp8Root --run-root $wp8Run
& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root $wp8Run --phase fork --confirm-live
& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root $wp8Run --phase support-preview --confirm-live
& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root $wp8Run --phase execute --family qwen_image_2_1 --confirm-live
& $wp8Python scripts/wp8_editor_comparison.py run-phase --project-root $wp8Root --run-root $wp8Run --phase candidate-review --confirm-live
```

Seal and validate the run, import any remaining primary scores, freeze the PM sample, import bound PM scores/adjudications and render a new report version. Scoring every emitted raw/final candidate, exact preservation coverage and required inspection scales are independent of receipt accounting. Verification replay is `not_run: no_verification_replay_seam`; planner/audit thinking gates stay off without matched per-stage measurements. Recovered rows stay lifecycle-incomplete and their timings cannot be called measured. `seal`, `validate`, `import-scores`, `select-pm-sample`, `report` and `record-delivery` ran on `wp8-final-e` and on `wp8-final-q` (report v001 each):

```powershell
& $wp8Python scripts/wp8_editor_comparison.py seal --project-root $wp8Root --run-root $wp8Run
& $wp8Python scripts/wp8_editor_comparison.py validate --project-root $wp8Root --run-root $wp8Run
& $wp8Python scripts/wp8_editor_comparison.py import-scores --project-root $wp8Root --run-root $wp8Run --score-file runs/wp8-inputs/remaining-primary-scores.json
& $wp8Python scripts/wp8_editor_comparison.py select-pm-sample --project-root $wp8Root --run-root $wp8Run
& $wp8Python scripts/wp8_editor_comparison.py import-scores --project-root $wp8Root --run-root $wp8Run --score-file runs/wp8-inputs/pm-scores-and-adjudications.json
& $wp8Python scripts/wp8_editor_comparison.py report --project-root $wp8Root --run-root $wp8Run
& $wp8Python scripts/wp8_editor_comparison.py record-delivery --project-root $wp8Root --run-root $wp8Run --version v001 --artifact-url 'https://claude.ai/artifact/REPLACE_WITH_ACTUAL_PRIVATE_ARTIFACT_ID'
```

Use the actual version returned by `report` and record delivery only after the PM privately publishes and verifies the exact local packet. The CLI rechecks packet hashes; it does not publish. No publication means delivery `not_run`. `wp8-final-e` report v001 was published privately and its delivery receipt recorded; `wp8-final-q` report v001 was published as a second private artifact and its receipt recorded. `run_accounting`, `scoring`, `lifecycle` and `delivery` remain separate gates; recording delivery cannot upgrade the first three. Commands emit one JSON line: exit 0 means command success, 1 a refusal/stopped phase, 2 usage/origin/root error. Neither exit 0 nor a sealed report proves comparison completeness or visual acceptance. See the [acceptance record](../tasks/archive/closed-20261231/R2_P7_WP8_HARNESS_TASK.md#acceptance) for CPU tests; runtime tests were not rerun for this docs-only update.

## Preflight before every GPU run (R3-GPU-PREFLIGHT)

Step 1 of any GPU smoke is `scripts/gpu_preflight.py --profile configs/preflight/<run-kind>.example.yaml --run <run-kind>` ([docs/gpu-execution.md](../docs/gpu-execution.md#step-1-of-every-gpu-run-the-cpu-preflight-r3-gpu-preflight-decision-3372-r-254-r-255)). CPU tests: `tests/unit/test_gpu_preflight.py` (every check fails closed with a named reason; a same-size tampered artifact fails under `full`) and `tests/unit/test_gpu_preflight_entry_points.py` (every entry point gates before its first model load or paid call and declares the GPUs it really uses; `generate_count_sets` continues an existing output only under `--resume`). A held lease on the run's real GPU is reported busy for each of the seven local-GPU kinds; an empty, wrong or undeclared `gpu_ids` is refused; an unreported resident process name fails closed. Probe doubles are labelled and never reported as live. The live preflight (real `nvidia-smi`, real lease) is `not_run` in the agent environment.

## Default test environment

The coding agent runs implementation/tests in an isolated project virtualenv and assumes CPU-only hardware unless explicitly detected and authorized otherwise. Default tests must be small, deterministic where appropriate, timeout-bounded and independent of paid services or large downloads.

Tests must exercise implemented behavior, not just imports. A test double may simulate transport, masks or device availability for logic tests, but must be named and reported as such. Never use a fixture image as a purported live editor result.

## CPU suite

Cover configuration precedence/validation, model-path defaults/overrides and project-local cache controls, source normalization and hashes, schemas and dependency cycles, policy gates, target IDs, normalized-to-pixel conversion, mask composition and protection conflicts, source/reference order, response parsing, no-op, missing outputs, bounded retries, timeout uncertainty, replay invalidation and artifact ownership.

Exercise dynamic scheduling with one and multiple simulated workers, heterogeneous task duration, dependency blocking, failure recovery, safe retries and unique artifact promotion. These tests verify the scheduler implementation, not GPU kernels or multi-GPU model correctness.

Tracked-profile sweeps list files with `tests/support/tracked_configs.py`; a `configs/overlays/vast-*.yaml` file is a fragment merged over a full profile, never loaded alone, so a sweep skips it through `is_partial_overlay` in `tests/support/tracked_profiles.py` (the one shared exemption; the other overlay examples are swept).

Use tiny images and in-memory fake model outputs for mask logic. Keep network off and use temporary directories within the test workspace. Verify that no test writes model data into the home-directory cache or installs packages outside the virtualenv.

## OCR service tests (R3-OCR-READERS)

CPU: `tests/unit/test_ocr_*.py` cover the wire and bounds, `/health`, `/ready`, request cap and signal routes (including a real loopback uvicorn listener with idle and held connections), the supervisor (slot retirement, give-up, stranded lease, unreaped-worker release, venv containment, Windows Job membership, a hard-killed front via `tests/support/ocr_front_probe.py`), the worker core (`die_with_parent` against a libc double) and settings refusals. Readers are labelled doubles (`tests/support/fake_ocr_backend.py`), never reported as inference. GPU: the 8 GB Windows round (O4) measured Surya, PaddleOCR-VL and the VLM reader before the O5 fixes; re-running it on the O5 bytes, Linux execution, H200 and multi-GPU are `not_run`. See [R3-ocr-readers](../docs/note/R3-ocr-readers.md).

## Cold start and scale-to-zero tests (R3-SERVICE-RESOURCES S6)

CPU: `test_service_cold_start*.py` (recorder rules: opener only, 2xx plus a counted load, null never 0, profile binding), `test_cold_start_harness.py` and `test_cold_start_probe.py` (the cycle with a labelled `FakeRuntime`: each refusal reason, deadlines from the profile, key never in a report, exit 0 as the only release, an attached gateway's zero-count answer drained and its exit 5 reported as `stopped_resident`, `httpx` and `httpx2` timeouts classified, interrupts and unexpected errors keeping the finished cycles, ownership handles closed per cycle, unparseable `nvidia-smi` output refused, a byte-bounded service-info read), `test_scaling_scale_to_zero_choice.py` (decision 418: every committed profile `latency_gated`/1/300, `batch` with `min_replicas: 0` and a positive idle period loads and is honoured, missing/null/invalid/inconsistent values refused, a Hypothesis property over class, min, max and idle) and `test_service_demand.py` (the `service_demand_waiting` gauge fed by the S3 dispatch runs: closed service set, labels equal to the targets' own front labels, release on every exit path, never negative, Hypothesis property, export on the correction front only) and `test_service_demand_clients.py` (each of the five production pools names its target service and uses the process gauge; a cancelled pause of the SAM 3, DINO and generation clients closes the run and ends the count). The harness's real process, HTTP and `nvidia-smi` side (`SystemRuntime`) and the live runs on the 8 GB profile and the H200 are `not_run` on CPU; they need `--confirm-live` and a GPU host.

## GPU smoke suite to provide

A simple documented script must accept model/config paths, output directory, GPU IDs/count or supported auto-discovery, worker limits, precision, sample count and time budget. It must support one GPU and multiple GPUs without code changes.

Sprint 2 delivers `qwen-live-smoke` and `qwen-audit-smoke`; Sprint 3 adds `qwen-concurrency-smoke`, `sam3-live-smoke` and the standalone `sam3_parity` module. Sprint 4 adds `editor-bootstrap`, `editor-live-smoke`, a separate SDXL service-concurrency harness, the Qwen-first C01-C14 evaluator and an application-injected Gemini qualification harness. The SAM smoke covers text/box/combined/no-detection/multiple/occluded inputs, true batch-size-two admission, continuous parent/child/board sampling and transient child exit/reaping. Parity compares cached and uncached mask output at binary IoU 0.999 or better.

The bounded Windows SAM gate has run on generated non-private fixtures and records original-size masks, no-detection, multiple candidates and transient-process cleanup. The Windows SDXL gate records empty/full/partial masks, source-canvas output, direct batch behavior, two independent service submissions coalesced into one micro-batch, raw candidates and transient process/GPU teardown. It does not establish naturalness or pixel-exact preservation. Repeat each live gate on every target accelerator/OS before making a deployment claim. Record actual devices, model/runtime revisions, effective configuration, source/region/result artifacts and peak parent/child/board memory separately.

A multi-GPU run should dispatch independent samples through the dynamic queue and verify which devices did actual work. If only one GPU exists, record the multi-GPU live test as not_run; do not silently pass a one-device run under a multi-GPU label.

## Cloud smoke suite

Gemini live tests require explicit permission, credentials and a bounded cumulative call budget. Use only a reviewed subset of two to six calls; two independent overlapping calls are sufficient for concurrency evidence, and an instruction-only/soft-guide A/B pair can reuse those same calls. Save raw candidates and compare requirements/preservation without hidden paste-back. A network timeout is not a reason for an unconditional retry. Cloud tests do not prove local editor correctness.

## Training smoke, if training is assigned later

Write a tiny bounded CPU training smoke using the actual training control flow with synthetic data and a tiny test model where feasible. State clearly that it is not a target-model quality test. GPU smoke must cover configured single-device and distributed training, synchronization, checkpointing and restart under a verified DDP/FSDP/DeepSpeed or equivalent strategy. Do not invent a trainer in the current inference scope.

## Evidence categories

Report unit, mock/contract, replay, CPU live, GPU live, cloud live, human-reviewed quality and server performance separately. Mark unavailable prerequisites as not_run/blocked and provide a reproducer for the user's GPU environment. Compilation is not inference. A passing mock is not an acceptable substitute for a required live gate.

Run the CPU contract suite on both Windows and Linux. Run native/live evidence separately for each operating system and accelerator. The current Windows/RTX 5070 Qwen result does not certify the Linux/H200 source build or deployment behavior.
