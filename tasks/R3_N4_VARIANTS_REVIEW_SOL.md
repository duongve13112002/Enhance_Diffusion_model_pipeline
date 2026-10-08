# R3-N4 GPU variants follow-up review

**VERDICT: PASS.** No P0-P2 finding in `0fb36af..ad10404`. The P3 fixes and tooling extension meet their stated CPU/source contracts. This verdict does not qualify GPU fit, inference, performance, quality or resistance to hostile installed startup code.

Reviewed commit: `ad10404ac839b47619668d65abb896af1588e593`, branch `r3-bounded-drift-20261006`, 2026-10-08. Assignment: fresh GPT-6.1 Sol reviewer, high effort, one reviewer; no independent runtime model/effort attestation is available. Reviewed the eight-file delta, the N4 GPU variants handoff at `tasks/R3_BOUNDED_DRIFT_TASK.md:2367`, both Fix 2 reviews, relevant callers, artifact downloader/bootstrap, profiles, manifests, binding, lifecycle and tests. No subagents, tracked runtime/document changes, staging, commit or push. This requested report is new and untracked. Credentials were never inspected; no network, provider call, real model load or CUDA initialization was performed.

## Findings

None. There is no reproduced or reasoned wrong result of severity P0-P2 to return to the implementer.

| Severity | Class | file:line | Steps | Observed vs expected | Reproduced/reasoned | Minimal fix |
|---|---|---|---|---|---|---|
| None | None | None | See coverage and probes below | Required refusals and evidence preservation observed | CPU tests/probes; live paths explicitly not_run | None |

The existing F1 residual remains **PM decision pending user review**. `scripts/n4_isolated_launch.py:3` explicitly acknowledges that installed venv startup hooks have already run. The new launcher and executing PS1 also execute before self-verification, and Git/Python/dependencies are trusted. `-I`, blob comparison and `.pth` hashes improve accidental-drift admission; they are not a separately trusted hostile-code boundary. This review neither approves nor reopens that PM residual as a new defect. No canonical venv hook was planted or changed.

## Per-item disposition and coverage

| Dimension / item | Result | Evidence and limits |
|---|---|---|
| F1 cheap hardening: isolated launch | Pass within stated boundary | PS1 line 64 uses `-I -B`; launcher lines 43-65 compares five admission files, including the executing PS1, to Git blobs before running the verifier or importing the project. Lines 103-125 enforce full binding and package origin. Real-Git snapshot probes below supplement the author's doubles. |
| Worktree `sitecustomize` / `.pth` | Pass | Plant both under root, src and scripts. No marker executes. Root additions are outside the execution trees and `bootstrap --help` exits 0; src/scripts additions exit 2 on the clean-tree gate. Tests also exercise isolated children and nonisolated refusal. |
| Edited entrypoint/verifier/PS1 | Pass | Real Git blobs reject modified comparison entrypoint and binder before marker execution. Tracked tests cover bootstrap entrypoint, checked-out PS1, and separately executing PS1. Self-modification before self-check remains F1 residual. |
| Startup provenance | Pass | `n4_binding.py:26` hashes canonical `sysconfig.purelib` `.pth` files and records the explicit CUDA environment allowlist. Tests exercise non-default CUDA values and exclusion of unrelated variables. Launcher logs and GPU/failure reports retain provenance; installed hooks are not disabled. |
| F2 create-new log / evidence preservation | Pass | PS1 line 44 uses `FileMode.CreateNew` before child work; suite's real child PS test preplants `ORIGINAL PROCESS-EXIT EVIDENCE`, observes nonzero refusal, unchanged bytes, no worktree and no failure-file overwrite. JSON freeze/report/metrics and attempts remain create-only. |
| R1 setup-failure reports | Pass | Real child PS plus labelled Git double fails after creating a test-owned worktree; exit 1, retained directory/log and sibling failure JSON with `stage:setup`, `status:setup_failed`, `model_loaded:false`. Invalid paths/timeouts refuse before child launch. Run/postflight failure uses unknown model-loaded state, not a false denial. |
| M3 failure-path postflight | Pass | `test_n4var_failure_path_postflight_drift_is_recorded`: `_torch` setup failure still causes second binding verification; postflight drift yields `failed_release`, retains first RuntimeError and ordered cleanup failure, and publishes that report. Success-path and nested interrupt/release tests also pass. |
| Variant identity / wrong name | Pass | All four exact lowercase values accepted by native PS parameter tests; `all`, `SMALL`, `unknown` refused. PS1 also binds selected profile identity to the parameter. No variant loop or model/dtype fallback. |
| Pinned bootstrap and wrong revision | Pass for PM path | PS1 obtains the selected committed profile's manifest path/digest and passes both. All four approved manifests validate; changing revision to 40 zeroes while retaining the original profile digest fails before acquisition. Launcher complete-tree binding independently rejects manifest/profile edits. Direct bootstrap without the digest is not the documented PM invocation; this result does not grant arbitrary manifests approval. |
| Wrong size/hash and partial cleanup | Pass with tiny labelled artifact doubles | Actual `ArtifactBootstrapper.ensure` and `HuggingFaceHubDownloader.download` reject extra-byte and same-size wrong-content files; destination absent, staging empty, digest cache removed. Interrupted Hub double leaves a partial cache file, then raises KeyboardInterrupt; actual cleanup removes cache/staging and releases its lock. Hard process death cannot run finally; inherited interrupted-staging recovery is inspected, not crash-tested here. |
| Network scoping | Pass in CPU scope | Native PS streaming test asserts HF online only for `bootstrap`, offline for comparison/verify, with restoration in `finally`. Downloader is reached only through explicit `DownloadPolicy(enabled=True)`; valid local verification with disabled acquisition makes no downloader call. Inference uses explicit `local_files_only=True` and a local path. No real network was attempted; arbitrary hostile dependencies are outside F1. |
| Project containment and caches | Pass in tested scope | PS ancestor/reparse/containment checks and `ProjectPaths` validation inspected. Hub double verifies all HF/XDG/temp directories are under its test project; returned file outside that project is refused before staging copy, then staging/cache are removed. No new global cache path or shared-filesystem service assumption. Concurrent link swaps remain outside the declared boundary. |
| Resource schema/seal/configuration | Pass | Strict/frozen/extra-forbid positive schema, exact four keys, complete committed-tree binding, selected policy sealed and rechecked before `_torch`. Non-default overrides cover every resource field for every variant; independent probes refuse invalid dtype, bool integer, numeric string, fractional byte budget and extra field. |
| Pre-load resource admission | Pass | `n4_gpu.py:74` computes full pinned weight bytes plus configured workspace bytes times requested batch; lines 287-306 warm up, admit, then invoke pilot/model loading. One-byte-short refusal for every variant; giant insufficient-memory wrapper test forbids pilot invocation. Resource-seal mismatch refuses before `_torch`. Budget is conservative planning, not a measured peak guarantee. |
| Strict release and post-exit gates | Pass in CPU/source scope | Allocator <= baseline and device free >= warmed baseline remain unchanged, with zero allocator warm-up requirements. PS1 queries process memory after Python exits even when run fails, refuses native query failure/nonzero or N/A memory, preserves run exit, and verifies only after those gates. Empty WDDM process output retains the documented inherited limitation; no real release claim. |
| Final verification gate | Pass with synthetic report doubles | `verify_result` accepts the labelled valid fixture; refuses failed allocator/device flags, failed status, wrong map, warm-up model-loaded true, nonisolated provenance, changed baseline and changed metrics digest. Uses real gate function, no GPU. |
| Per-variant PM commands / docs | Pass | Four separate invocations, unique direct-child run worktrees and logs, no surrounding Tee/redirection, selected manifest bootstrap, unique freeze/report/metrics names within each fresh worktree, strict release/post-exit verification. Refused retries preserve existing evidence. Handoff's precommit HEAD text is historical implementation-state provenance; use reviewed `ad10404` explicitly or verify HEAD still equals it before the documented HEAD expression. |
| Lifecycle / concurrency / errors | Pass in assigned scope | Synchronous one-variant evaluator, no new persistent process or service pool. Existing cleanup/first-interrupt tests pass, setup/run evidence states remain distinct. No service concurrency claim added. |
| Security / secrets / dependency scope | Pass | Only allowed tracked paths inspected; model manifests are metadata. Canonical venv read-only; no install, secret access, cloud fallback or provider use. No dependency changes; the Pydantic schema APIs execute in the passing validation tests. |

## Commands and independent probes

Windows canonical Python 3.12.10, pip 25.0.1 metadata, pytest 9.1.1. The file-backed test runner asserts canonical interpreter, disabled user site, disabled bytecode and worktree package origin. All review temp files, basetemps and Hypothesis storage are under `.tmp/review-n4var`. CPU tests use labelled GPU/Git/driver/model doubles where applicable.

```powershell
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/src'
$env:TEMP = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/review-n4var/temp'
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/review-n4var/hypothesis'
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B .tmp/review-n4var/run_tests.py tests/unit/test_n4_preservation.py tests/unit/test_evidence_hash_scopes.py -n 2 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/src --basetemp=.tmp/review-n4var/pytest -p no:cacheprovider
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B .tmp/review-n4var/probes.py
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B .tmp/review-n4var/bootstrap_probes.py
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B .tmp/review-n4var/verify_probes.py
```

**319 passed in 76.27 seconds**, one complete permitted-file run. `git diff --check` passes. Native PS streaming/parameter/failure probes are tracked tests in that run, not separately replayed. Hypothesis used the default derandomized CPU profile; no new input grammar warrants a broad explore replay.

Independent probe sources and logs are retained in `.tmp/calibration/review-n4var-evidence/` (ignored; about 42 KiB). The launch probes use a `git archive` of only src/scripts/configs, a new scratch Git index/repository and a read-only object alternate to the canonical repository; no canonical ref/index change or commit. The exact child command is:

```text
<canonical python> -I -B <snapshot>/scripts/n4_isolated_launch.py
  --code-root <snapshot> --implementation-commit ad10404ac839b47619668d65abb896af1588e593
  --powershell-path <worktree>/scripts/n4_gpu_release_fix2.ps1
  --entrypoint bootstrap -- --help
```

Steps: run clean help; write marker-producing `sitecustomize.py` and `review-startup.pth` separately in root/src/scripts, invoke the same child, verify marker absent, remove own planted files; prepend the same marker code to the comparison entrypoint and binder separately, verify exit 2/hash mismatch and no marker, restore bytes. Results: clean/root exit 0; src/scripts exit 2/dirty-tree; both edited admission files exit 2/exact target hash mismatch. This is a real Git/Python check, not GPU inference.

Revision probes load each original pinned profile/manifest, replace only manifest revision with `0000000000000000000000000000000000000000` in scratch, and call `approved_manifest` with the original profile digest: all four refuse `digest mismatch`.

Artifact probes pass a tiny explicitly synthetic manifest (`review/synthetic`, revision `a` repeated 40 times, one `tiny.bin`, contents `REVIEW ONLY`) to the real bootstrap/downloader with a fake `hf_hub_download`. The fake checks exact revision/repo and project-local environment, writes normal/extra-byte/same-size-wrong/partial bytes, or returns an existing reviewer fixture outside the synthetic project. No Hub import/request occurs; socket construction/connection is forbidden by the probe harness. Results: valid acquisition and subsequent download-disabled verification succeed with one fake call; size/hash/interrupt/outside cases refuse and remove staging/cache. These test files are not real model artifacts.

Harness corrections are disclosed: initial scratch Git alternates used Windows CRLF, which Git treated as an invalid object path; changed to LF bytes before any launch probe ran. Launch/revision probes then passed, but the artifact harness incorrectly indexed `VerifiedArtifactSet.files` as a dict; installed source declares `tuple[Path, ...]`. Corrected to element 0 and ran only the unfinished bootstrap/schema section through `bootstrap_probes.py`. Those setup/assertion mistakes are not product defects or mutant kills; successful launch/revision probes were not rerun.

## Targeted mutations

At most three copied-source mutation targets: the two admission-byte attacks above plus one resource refusal mutant. No fourth mutant or unchanged lifecycle replay.

| Target | Mutation / command | Observed | Classification |
|---|---|---|---|
| M1 comparison entrypoint | Prepend marker write; real isolated bootstrap admission | Exit 2 before marker | Rejected attack, not a regression-mutant suite run |
| M2 binder | Prepend marker write; same admission | Exit 2 before marker | Rejected attack, not a regression-mutant suite run |
| M3 resource budget | In copied `n4_gpu.py`, replace `if free_bytes < required:` with `if free_bytes < 0:` | Four `DID NOT RAISE CalibrationError` failures at test line 536; source origin explicitly names copied package | Killed by all four variant boundary cases |

M3 actual invocation uses canonical Python `-B .tmp/review-n4var/admission_mutant.py tests/unit/test_n4_preservation.py -k resource_admission_pinned_variant_and_boundary -n 1 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/review-n4var/checkout/src --basetemp=.tmp/review-n4var/pytest-mutant -p no:cacheprovider`, with `PYTHONPATH` changed to that same copied src. One initial PowerShell target-count check used the wrong `String.Split` overload and stopped before editing/testing; corrected to regex match count, then one mutant run. Old author mutants are not rerun or independently claimed as verified.

## Configuration audit

Resource schema: `GpuResourcePolicy`, `n4_gpu.py:39`. Every field required, strict, frozen, extras forbidden. Resource file required at `configs/evaluation/r3-n4-gpu-resources.json`; exactly four variants (`n4_gpu.py:56`). Definitions used below:

- **O:** passing `test_n4var_resource_config_nondefault_overrides[variant]`: dtype float32, max batch 3, max side 532, workspace 123456, and zero workspace rejection.
- **B:** passing `test_n4var_resource_admission_pinned_variant_and_boundary[variant]`: configured weight-plus-workspace calculation and one-byte-short refusal.
- **G:** passing `test_n4var_giant_profile_refuses_incompatible_compute`: production float32/batch 2/side 532 refused.
- **S:** passing `test_n4var_resource_seal_mismatch_refuses_before_torch`; **L:** passing `test_n4var_giant_insufficient_memory_refuses_before_pilot`.

| Configuration path / file line | Value in committed profile | Validation / consumption | Override or failure evidence | Literal class |
|---|---|---|---|---|
| resources.small.dtype, line 3 | float16 | enum; requested dtype equality | O[small], schema probes | configurable |
| resources.small.max_batch_size, line 4 | 2 | positive integer; batch <= cap | O[small], B[small], strict bool refusal | configurable |
| resources.small.max_input_long_side, line 5 | 518 | positive integer; max(tile, global) <= cap | O[small], strict string refusal | configurable |
| resources.small.workspace_bytes_per_batch, line 6 | 536870912 | positive integer; multiplied by batch | O[small], B[small], M3 | configurable |
| resources.base.dtype, line 9 | float16 | enum; equality | O[base], schema probes | configurable |
| resources.base.max_batch_size, line 10 | 1 | positive integer; batch cap | O[base], B[base] | configurable |
| resources.base.max_input_long_side, line 11 | 518 | positive integer; geometry cap | O[base] | configurable |
| resources.base.workspace_bytes_per_batch, line 12 | 805306368 | positive integer; budget arithmetic | O[base], B[base], M3 | configurable |
| resources.large.dtype, line 15 | float16 | enum; equality | O[large], schema probes | configurable |
| resources.large.max_batch_size, line 16 | 1 | positive integer; batch cap | O[large], B[large] | configurable |
| resources.large.max_input_long_side, line 17 | 518 | positive integer; geometry cap | O[large] | configurable |
| resources.large.workspace_bytes_per_batch, line 18 | 1073741824 | positive integer; budget arithmetic | O[large], B[large], M3 | configurable |
| resources.giant.dtype, line 21 | float16 | enum; equality | O[giant], G | configurable |
| resources.giant.max_batch_size, line 22 | 1 | positive integer; batch cap | O[giant], G | configurable |
| resources.giant.max_input_long_side, line 23 | 518 | positive integer; geometry cap | O[giant], G | configurable |
| resources.giant.workspace_bytes_per_batch, line 24 | 2147483648 | positive integer; budget arithmetic | O[giant], B[giant], L, M3 | configurable |

The new resource file is itself the committed example/profile; there are no hidden resource defaults. Giant: 4,546,005,432 pinned weight bytes + 2,147,483,648 configured workspace bytes at batch 1 = **6,693,489,080 warmed free bytes**. Exact boundary and one-byte-short refusal passed. Admission records `peak_fit_verified:false`; it is not an upper-bound proof of all runtime allocations or host RAM availability.

| Other new/changed value or retained literal group | Schema / source / example | Validation and test evidence | Literal class |
|---|---|---|---|
| Variant | Required PS1 `Variant`; four separate PM commands | Lowercase enum plus selected profile equality; `pm_variant_validation` | configurable |
| ProjectRoot | Required PS1 path; PM commands | Resolve/containment/reparse checks; parameter override and invalid-path tests | configurable |
| RunWorktree | Required PS1 path; per-variant worktree names | Direct child under project `.tmp/worktrees`, correct suffix, absent; setup/invalid-path tests | configurable |
| ImplementationCommit | Required PS1/launcher value; reviewed ad10404 | Full lowercase 40-hex, HEAD/clean/full blob map; launch and existing binding tests | configurable |
| OutputLog | Required PS1 path; per-variant PM logs | Under project `.tmp`, reparse check, exclusive create; existing-log/invalid-path tests | configurable |
| DriverTimeoutSeconds | Required finite positive float; PM 10 | Forwarded to wrapper; override 0.7 and invalid-zero/deadline tests | configurable |
| VisibleGpuId | Required nonnegative integer; PM 0 | Child environment override 3; exactly-one-device tests | configurable |
| ArtifactLockTimeoutSeconds | Required finite positive float; PM 30 | Bootstrap forwarding 0.5 / PS 0.4; zero refusal tests | configurable |
| ArtifactStaleLockSeconds | Required finite positive float; PM 7200 | Bootstrap forwarding 75 / PS 1.2; zero refusal; actual bootstrap also enforces its existing minimum age | configurable |
| AllowDownload | Explicit switch; PM commands | Enabled only around bootstrap; download-disabled verification and native PS scope test | configurable |
| Manifest digest/revision/file sizes/hashes | Selected existing pinned profiles/manifests | Four approval/revision probes, pre-acquisition digest test, size/hash bootstrap probes | artifact-bound |
| Pinned CPU freeze digest and predecessor records | Existing PM command / binder constants | Existing predecessor/digest/identity tests pass; historical live records not regenerated | artifact-bound |
| Resource seal and report fields/status names | Freeze `gpu_resources`; explicit JSON schemas | S, L, failed-postflight test, final-verifier probes | protocol-bound |
| Admission closure, dispatch enum, 40-hex syntax, LF normalization | Launcher named files / commands / canonical text protocol | Native/Git admission probes; PS1 mismatch and CRLF tests | protocol-bound |
| `.pth` names/hash and CUDA environment allowlist | `startup_provenance` | Real isolated child provenance plus allowlist test | protocol-bound |
| Derived HF_HOME | `<run>/.cache/huggingface` | Source inspection; native scope test; actual downloader scoped-env probe | protocol-bound |
| Derived HF_HUB_CACHE | `<run>/.cache/huggingface/hub` | Same; downloader uses project `.cache/models/<digest>` | protocol-bound |
| Derived HF_XET_CACHE | `<run>/.cache/huggingface/xet` | Same; actual downloader disables Xet and scopes its cache | protocol-bound |
| Derived TORCH_HOME | `<run>/.cache/torch` | Source inspection and explicit loader cache_dir/local-only tests | protocol-bound |
| Derived TEMP/TMP | `<run>/.tmp/n4var/temp` | Native child tests and downloader scoped temp probes | protocol-bound |
| Freeze/report/metrics/failure names and package/venv path layout | Variant prefix, calibration directory, log sibling, explicit Windows PS adapter | Create-only lifecycle tests; source-origin assertions; setup failure test | protocol-bound |
| Exclusive creates, link/reparse refusal, no fallback, zero allocator/strict release checks, `-I -B`, positive-budget bounds | Named admission/publication/release invariants | Refusal tests, baseline tests, M1-M3, independent verifier probes | safety-bound |
| Synthetic payloads/markers/fixture commits, timeouts and copied-source mutation | Tests and reviewer-owned probes only | Labelled CPU evidence, never runtime artifact/provider approval | test-only |

No new provider/endpoint, model family/task/format, service worker topology, retry policy, generation steps/guidance/strength/seed, host RAM ceiling or warm-pool lifecycle is introduced. Existing selected model profiles retain their settings. Resource reserves materially affect admission and live in the config. No changed-path production literal is left unclassified or disguised as a deployment safety setting.

## not_run

GPU/CUDA, model load/inference, downloads, providers/network, real detached GPU PM invocation, real nvidia-smi query/release, giant/base/large peak-fit or host-RAM measurement, quality/latency/performance/held-out evaluation, threshold adoption, Linux/Ubuntu/CI, full repository suite, dependency install, canonical venv startup tampering, concurrent hostile swaps, hard-kill crash recovery, old author-mutant replays, ruff/format/flake8/mypy, commit and push: **not_run**. These are either explicit task exclusions, previously owned unchanged checks, or live/PM acceptance gates. No CPU double is described as live qualification.

## Git and cleanup

Initial tracked Git status was clean at ad10404. Only this requested review report is added; tracked files remain unchanged. Reviewer Git operations used only a scratch repository/index and read-only canonical objects; no worktree registration or canonical refs were changed. All test/probe child processes finished.

Owned cleanup target was verified as exactly `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/review-n4var`, inside this workspace. A no-follow inventory inspected every entry: **8,531,374 bytes, 1,888 files, 967 directories, zero reparse points**. Automatic approval review rejected native PowerShell `Remove-Item -LiteralPath <exact target> -Recurse -Force` before execution with **blocked by policy**. No alternate deleter, workaround or escalation. **Zero bytes reclaimed**; reviewer scratch remains (8.14 MiB). Small cited sources/logs/inventory are retained separately under `.tmp/calibration/review-n4var-evidence/` (42,458 bytes at inventory time). No models, venv, credentials, prior evidence, other scratch or running-task trees were deletion targets.

## Handoff

- **Current status:** Review complete, **PASS** in assigned CPU/source scope; no P0-P2 findings. GPU live and F1 PM decision remain distinct.
- **What was already done:** Delta/caller/configuration review; 319 permitted tests passed; real Git startup/admission attacks refused; four pinned-revision refusals; synthetic bootstrap size/hash/interrupt/path probes; final-verifier refusals; resource mutant killed in four variants; row-by-row audit; safe cleanup attempted and blocked.
- **What the next agent must do:** PM retains/triages the already documented F1 residual, verifies the exact reviewed commit before any separately authorized variant invocation, reviews live resource/release/process-exit evidence, and removes the reviewer-owned scratch when policy permits. No additional fix attempt is required by this review.
- **What must not be repeated:** Do not replay these tests for identical bytes without a new concern, rerun old mutants, overwrite worktrees/logs/seals/reports, relax strict memory baselines, silently substitute variant/dtype, treat resource planning as measured fit, inspect secrets, or bypass the cleanup rejection. Do not label this review as GPU/live qualification.
