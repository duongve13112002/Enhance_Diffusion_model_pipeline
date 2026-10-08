# N4 selectable precision: Sol review, round 1

Date: 2026-10-08. Assignment: fresh GPT-6.1 Sol review, high effort, followed by a separate Claude review. Scope: commit `d03d8a291161eaf5dfbb3331981e8b9356e8d6d2`, delta `b395f68..d03d8a2`, branch `r3-bounded-drift-20261006`.

**VERDICT: PASS** for the reviewed CPU/source contract. No P0-P2 finding, and no reproduced precision-selection, admission, evidence-binding or cleanup defect. This is not live CUDA qualification or permission to promote a variant. The four historical float16 GPU runs retain their original precision and evidence class.

## Scope and method

Read the repository rules, entry indexes, relevant lessons, the N4 precision task brief/configuration impact/audit, N065, the supplied Gemini pre-mortem, all changed runtime/configuration/launcher paths, callers and relevant tests. Reviewed the 21-file commit delta, including continuity and research documentation. No tracked file was changed; only this requested, previously untracked report was added. No commit or push.

The review followed the committed accidental-drift boundary: clean reviewed source/configuration, hash-bound archive inputs, immutable/create-only evidence and an isolated child. It does not claim protection against same-user replacement of Python, Git or a trusted launcher. No secrets, real model artifacts, GPU operations, downloads, provider requests or network calls were used. Selected-version APIs were checked against installed primary source instead of the network: torch CUDA capability/backends and Module.to; Transformers from_pretrained dtype documentation. Canonical Python and pip origins were checked; pip reports 25.0.1. Real backend flag setters in the tracked tests execute only in isolated CPU children.

## Findings and sibling sweeps

**Blocking findings: none.** There is no P0-P2 finding requiring reproduction steps or a minimal fix.

| Bug class / siblings examined | Evidence and result |
|---|---|
| Validation and implicit fallback | Required strict pilot/resource schemas; canonical float32/float16/bfloat16; aliases, mixed case, whitespace, null/missing, unknown dtype and non-boolean TF32; CPU restrictions; all four profiles. Configured null/missing values refuse. Omitted invocation arguments preserve the explicit profile; they are not missing configured values. Explicit dtype override must equal the selected precision. PASS. |
| Admission and numerical width | All 12 variant/dtype combinations, exact free-byte boundary and boundary minus one, non-default workspace budgets, dtype-policy disagreement, batch/geometry ceilings and giant float32 at 8 GiB. Both weight and workspace reserves scale by 4/2 for float32. Giant requires 13,386,978,160 bytes; the real admission function refuses before the pilot/model-load boundary in a CPU double. PASS. |
| Global state and lifecycle | Both independent TF32 backends, ignored setters, true/false, asymmetric ambient flags, all dtypes, loader/transfer/forward/interrupt/OOM paths, warm-up and release failures. Reviewer probes add warm-up RuntimeError/KeyboardInterrupt and constructor failure with exact flag restoration. Native BF16 refusal has no dtype fallback. Release/postflight failure cannot return successful acceptance. PASS. |
| Identity, binding and replay | Six distinct dtype/TF32 identities; rehashed precision tampering; v2-to-v3 refusal; seal/run/pilot/post-run checks; all six ordered cross-dtype reuse pairs at runner and pilot entry. Reviewer probes refuse before torch/prerequisites. PASS. |
| Output publication and collision | Existing report, existing metrics, wrong legacy float16 label, and an existing name containing both dtype labels. Existing bytes remain identical and compute is not reached; wrong dtype label refuses. Create-only seal/report/metrics/log and one-attempt markers remain in place. PASS. |
| Launch, source drift and platform | Actual execution_binding at reviewed HEAD includes all 12 changed files under src/scripts/configs. Launcher checks its admission blobs before importing the project, then verifies the complete runtime/configuration tree. Tracked tests cover dirty/untracked/ignored executable additions, reparse points, EOL normalization, external PS1 mismatch, nonisolated startup and child import precedence. Windows PM adapter uses one variant/dtype, identical seal/run overrides and strict post-exit gates. PASS in CPU/static scope. |

The pre-mortem's relevant N4 classes 1.3-1.5, 2.3, 4.4-4.5, 5.2 and 7.1-7.3 are covered. Other-service editor/embedding changes are outside this delta. TF32 is not claimed to affect integer pixel hashing. Resource admission uses the documented conservative full pinned F32 file reserve; it does not pretend to measure exact tensor payload or peak VRAM.

## Coverage table

| Requested dimension | Files / contract | Review evidence | Result |
|---|---|---|---|
| Canonical configured dtype and overrides | n4_preservation.py:46,79,121; n4_gpu.py:50,56,466 | Strict schema/required-field tests, PM header tests, 10 additional invalid-override probes | PASS |
| Explicit override rule; no silent fallback | n4_gpu.py:66-73; N065; task command | Profile/resource mismatch refusal; explicit validated override at seal/run/pilot; unsupported native BF16 test | PASS |
| Admission weight/workspace arithmetic | n4_gpu.py:76-106; resource JSON | All variants/dtypes and non-default budgets; giant preload refusal | PASS |
| Both TF32 flags before load, readback, record | n4_preservation.py:144-164,733-768; n4_gpu.py:337-340 | Setter/readback doubles, exact loader kwargs, real isolated CPU flag tests, report checks | PASS |
| Warm-up selected dtype/protocol | n4_preservation.py:636-711 | All variants/dtypes; exact synthetic tensor dtype; numerical identity and flag provenance | PASS |
| Precision-sealed evidence | n4_gpu.py:185-205,241-255; n4_pilot.py:305-315,471; n4_isolated_launch.py:75-100 | Rehashed mismatch, post-run tamper table, six cross-dtype reuse pairs in both owners | PASS |
| Historical output preservation | n4_gpu.py:128-141,230-264; PM script | Create-only publication tests plus four reviewer collision forms | PASS |
| Isolated child and changed-file startup closure | n4_binding.py:89-161; n4_isolated_launch.py:43-65,120-146 | Real clean committed binding inventory; isolated child attack table; general evidence scope tests | PASS |
| Single-variant/dtype PM command | n4_gpu_release_fix2.ps1; task example | Required case-sensitive parameters, unique worktree/log/output names; offline restoration, child exit propagation, release verification and after-exit memory doubles | PASS, live command not_run |
| Configuration, literals and docs | Six profiles; task audit; N065 and note index; continuity records | Row-by-row audit below; approved artifact/configuration values retained; no hidden dtype/TF32 default | PASS |
| Security, errors and cleanup | Existing contained-path/read-only archive/create-only contracts; TF32 ownership additions | No secrets access; dummy fixtures; failure/interrupt restoration and fail-closed release evidence | PASS, CUDA residency not_run |
| Quality and performance | Exploratory result limitations | No thresholds, held-out fit, variant promotion, equivalence or speed claims added | not_run |

Warm-up `dinov2-library-warmup-v1` already parameterized dtype. Its operations, artifact-derived shapes and release rules remain unchanged; mandatory TF32 provenance does not require a new operation protocol. Continuation/comparison v3 appropriately requires the new precision binding and rejects old seals. The generic execution-map v2 still binds committed blobs; its data structure did not change.

## Configuration audit

Review changes no runtime configuration. The implementation audit is verified below, with one row for every changed configured value and additional rows for override/derived behavior. Profile names below are under configs/evaluation/.

| Configuration path / changed value | Validation | Example/profile | Override or failure evidence | Literal class |
|---|---|---|---|---|
| N4PilotSettings.dtype, small | Required strict canonical Precision | r3-n4-gpu-small.json: bfloat16 | all_variant_admission[*-small], loader_exact_dtype_and_tf32, override probes | configurable |
| N4PilotSettings.dtype, base | Same | r3-n4-gpu-base.json: bfloat16 | all_variant_admission[*-base], aliases/case/null, resource mismatch | configurable |
| N4PilotSettings.dtype, large | Same | r3-n4-gpu-large.json: bfloat16 | all_variant_admission[*-large], canonical override validation | configurable |
| N4PilotSettings.dtype, giant | Same | r3-n4-gpu-giant.json: bfloat16 | explicit_overrides_and_resource_arithmetic; giant float32 preload refusal | configurable |
| N4PilotSettings.allow_tf32, small | Required strict bool; both setters/readback | r3-n4-gpu-small.json: false | true/false loader/runner cases, strict bool/missing refusal | configurable |
| N4PilotSettings.allow_tf32, base | Same | r3-n4-gpu-base.json: false | Shared strict schema, true/false overrides and ignored-backend refusal | configurable |
| N4PilotSettings.allow_tf32, large | Same | r3-n4-gpu-large.json: false | Same shared validation/runtime controls | configurable |
| N4PilotSettings.allow_tf32, giant | Same | r3-n4-gpu-giant.json: false | explicit_overrides_and_resource_arithmetic[true/false], strict schema | configurable |
| N4PilotSettings.allow_tf32, CPU primary | Required bool; true fails CPU coherence | r3-n4-archive-pilot.json: false, existing float32 | cpu_tf32_refused; every_setting_required; CPU loader regression | configurable |
| GpuResourcePolicy.dtype, small | Required canonical dtype; matches selected unless explicit override | r3-n4-gpu-resources.json: small/bfloat16 | all-variant arithmetic; non-default resource override[small]; missing dtype | configurable |
| GpuResourcePolicy.dtype, base | Same | Same: base/bfloat16 | all-variant arithmetic; non-default resource override[base]; alias/case/null | configurable |
| GpuResourcePolicy.dtype, large | Same | Same: large/bfloat16 | all-variant arithmetic; non-default resource override[large] | configurable |
| GpuResourcePolicy.dtype, giant | Same | Same: giant/bfloat16 | all-variant arithmetic; non-default resource override[giant]; F32 refusal | configurable |
| CLI --dtype / PM -Dtype | Canonical choices; PS1 exact case; selected values revalidated | Task single giant/bfloat16 invocation; PM requires a choice | PM parameter cases; explicit overrides; reviewer invalid-override table | configurable |
| CLI --allow-tf32 / PM -AllowTf32 | true/false strings translated to strict bool; omission retains profile | Task -AllowTf32 false; true is separately bound | runner/loader true/false; strict bool tests; PM stream test forwards true | configurable |
| Derived weight/workspace reserve | Width 2 for 16-bit, 4 for F32; selected policy dtype checked; existing workspace and batch remain configured | Existing per-variant budgets in resource JSON | 12 variant/dtype boundaries; non-default workspace; giant 8 GiB refusal | protocol-bound width ratios; configurable budgets; safety-bound conservative pinned-file reserve |
| Runtime backend state | Both selected flags set/read back before computation; exact prior flags restored | Explicit profile false or invocation true | ignored setter per backend; real CPU flags; reviewer failure restoration | configurable selection; safety-bound ownership/readback |
| Native BF16 support | Native CUDA support required, including_emulation=False | Preferred GPU bfloat16; no substitute | bfloat16_unsupported_no_fallback | safety-bound |
| Precision digest / continuation / report schema | Canonical dtype+TF32 SHA256; mandatory comparison at consumers | v3 seals/reports and warm-up parameter provenance | six identities; rehashed mismatch; postrun tamper; cross-dtype reuse | protocol-bound |
| Output/worktree/log labels and publication | Selected variant/dtype label; containment and create-only writes | Task unique worktree/log; variant/dtype report prefix | existing log/report/metrics and wrong-label refusal; reviewer collision probes | configurable paths; safety-bound publication/labels |

The remaining mandatory inventory dimensions have no deployment change: DINOv2 family/variants and pinned F32 safetensors/config/processor artifacts; local pinned provider/repository/path; single visible CUDA device; existing batch/concurrency/CPU-thread and geometry/metric settings; existing driver/artifact lock deadlines; project-local caches/temp/output roots; on-demand load and strict release. No new GPU topology, RAM/VRAM fit claim, retries, seed, guidance, steps or provider endpoint is introduced. MS-SSIM auxiliary stays explicitly CPU float32. Corresponding existing schema, artifact, resource, lifecycle and PM contract tests passed in the permitted module.

Literal review: dtype names, byte widths, hash serialization, field keys and schema versions are protocol-bound; existing model identities/shapes/normalization are artifact-bound; contained/create-only publication, CPU/native-support restrictions and verified restoration are safety-bound; deployment selections/budgets/paths are configurable; synthetic arrays, fake handles and mutation substitutions are test-only. No unclassified literal or hidden material default was found in the changed path.

## Commands and results

Canonical interpreter: D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe. Worktree source: D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/src. Review environment used PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1 and the forward-slash worktree PYTHONPATH. TEMP/TMP and Hypothesis storage were under .tmp/review-n4prec-sol/. Parent/package origin was asserted before testing; tracked test_import_origin checks the test workers, and isolated/copy children assert their own package origins.

```powershell
$py = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$src = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/src'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = $src
$env:TEMP = (Get-Location).Path + '/.tmp/review-n4prec-sol/temp'
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = (Get-Location).Path + '/.tmp/review-n4prec-sol/hypothesis'
& $py -B -m pytest tests/unit/test_n4_preservation.py tests/unit/test_evidence_hash_scopes.py -q -n 2 -o pythonpath=$src -o cache_dir=.tmp/review-n4prec-sol/pytest-cache --basetemp=.tmp/review-n4prec-sol/pytest --hypothesis-profile=explore
& $py -B -m pytest .tmp/review-n4prec-sol/test_review_probes.py -q -n 0 -o pythonpath=$src -o cache_dir=.tmp/review-n4prec-sol/pytest-cache --basetemp=.tmp/review-n4prec-sol/probe-pytest
& $py -B .tmp/review-n4prec-sol/mutate_review.py
& $py -B .tmp/review-n4prec-sol/check_copied_baselines.py
git diff --check b395f68..d03d8a2
```

| Check | Actual result / evidence class |
|---|---|
| Permitted tracked suite; only one test_n4_*.py exists | 404 passed in 86.02 s, exit 0; bounded CPU/unit/mock contracts, including real CPU torch operations and isolated backend setters |
| Reviewer probes | 39 passed in 3.27 s, exit 0; source binding inventory, six dtype-reuse pairs at two entry points, four output collision forms, ten invalid overrides, twelve interrupted warm-ups, six failed constructors |
| M1: omit warmup_tf32_restore at n4_preservation.py:690 | Killed, exit 1: 12 failed / 27 deselected in 0.84 s; exact asymmetric-state restoration assertion |
| M2: disable precision_output label rejection at n4_gpu.py:139 | Killed, exit 1: 1 failed / 38 deselected in 0.94 s; wrong-label run reached forbidden torch boundary |
| Restored copied-source controls | M1: 12 passed / 27 deselected in 0.57 s; M2: 1 passed / 38 deselected in 0.69 s. Restored src/configs bytes compared to original files; package and both changed module origins asserted in each child |
| Commit diff whitespace | Passed, exit 0 |
| Git source/config status | Clean at initial inspection and after all tests; actual HEAD is d03d8a2, unlike the historical pre-commit implementer snapshot |

Mutants changed only reviewer-owned copied source; one worker per mutant, two mutants total, neither was an author mutant replay. No collection/setup error counted as a kill. Canonical reviewer probes passed before mutation; the copies were then restored and their focused baselines checked after the mutant runs. Probe scripts and copied trees are disposable; this report records their exact target substitutions, selectors, behaviors and results.

## not_run and limits

- GPU discovery/compute, actual model loading, BF16 hardware support/quality/fit/release, after-exit nvidia-smi, provider/network/download calls: forbidden in this assignment. Their CPU doubles do not establish live acceptance.
- The documented PM command, independent Claude review, Linux execution, CI, visual/held-out quality, speed/performance and numerical equivalence: pending, not inferred from Windows CPU results.
- Broad tests outside the two permitted modules; Ruff/format/flake8/mypy reruns; author mutant replays and a third reviewer mutant: not_run. No concrete static-check suspicion arose, and two additional mutation controls covered the new reviewer risks.
- Historical private/archive float16 GPU results were not rerun or rewritten. The report makes no new threshold or promotion claim.

## Handoff

- **Current status:** PASS for this round-1 CPU/source review of d03d8a2; live acceptance and the separate Claude review remain pending. Only this untracked report is added; no tracked edits, commit or push.
- **What was already done:** exhaustive delta/caller/configuration/literal/documentation review, all 404 permitted tests, 39 additional CPU probes, two killed copied-source mutants and restored controls. No blocking defect found.
- **What the next agent must do:** complete the assigned independent Claude review; PM reconciles the two reports and current Git snapshot, then performs a fresh single variant/dtype invocation under existing authorization. Check native BF16 support, selected dtype, both recorded TF32 flags, warm-up identity, admission, strict in-child release and post-exit memory separately. Keep every output immutable and exploratory.
- **What must not be repeated:** no historical float16 relabel/rebind/overwrite; no promotion from exposed rows; no silent precision fallback; no repeated unchanged broad checks or author mutants; no model/GPU/network work under this reviewer authorization; no changes to tracked source or publication by this reviewer.

Cleanup: automatic approval review rejected the native PowerShell recursive deletion of the explicitly validated reviewer-owned `.tmp/review-n4prec-sol` tree as `blocked by policy`. No deletion or workaround was performed; reclaimed space is zero. Read-only inventory after the rejection found 2,693 files, 15,391,670 bytes and zero links/reparse points. The reviewer scratch remains for PM cleanup. No pre-existing task tree, real evidence, models or environment was targeted. Final Git status shows only `?? tasks/R3_N4_PRECISION_REVIEW_SOL.md`; tracked diff is empty and HEAD remains d03d8a2.
