# R3-PREC attempt 2 — precision scope redesign

## Task brief

- **Task name:** R3-PREC A2, redesign at ab4fedd9767545b7822ae198b63a69dec494723e.
- **Responsible role:** Implementer; PM owns fresh reviews and Git delivery.
- **Task difficulty and assigned model:** High-risk; GPT-6.1 Sol requested by user, no model override made in this session.
- **Reasoning effort and reason:** High requested; process-wide numerical state and evidence binding.
- **Preloaded skills:** Repository config-audit and handoff-report.
- **Objective:** Close R2-S1, R2-S2 and Claude P3-1..3 against the user's exact-state invariant; retain accepted fix-round behavior elsewhere.
- **Current status:** REVIEWING; uncommitted CPU/source candidate, fresh reviews and live qualification pending.
- **What was already done:** Read entry docs, parent rules, lessons digest, template, both delta reviews and their probes; canonical Python/source origin and installed Torch verified.
- **Scope and affected files:** resources.py precision scope, YAML malformed-key boundary, precision evidence contracts, regression fixtures/tests, N065 and its index; exact final list below.
- **Expected output:** Uncommitted candidate and evidence-rich handoff.
- **Acceptance criteria:** Capture before mutation; declared-selector-only writes; exact restoration/readback on all exits; contradictory/missing evidence refuses; requested delta tests/static checks and 3–6 copied-tree mutants.
- **Constraints and security cautions:** No installs, GPU/model/provider/network calls, credential inspection, Git writes, PM-owned file edits, venv creation/junctions or in-place probes/mutants. Canonical venv read-only; project-local scratch; faulthandler; <=2 pytest workers.
- **What must not be repeated:** Broad matmul setter, normalization of inherited state, evidence-pin rebinding, accepted fix-round rework, environment workarounds or full-suite runs.

### Research required before code

Verify installed Torch 2.14 selector universe, getter resolution, inheritance/DEFAULT, legacy flags, broad matmul API, available restoration APIs and mutation footprint. Reuse copied reviewer probes; distinguish source inspection from CPU selector experiments.

### Configuration impact

No new deployment setting or profile default. Existing explicit allow_tf32 remains configured at editor.local/local_services, segmentation and knowledge.embedding (assembled into ManagedEmbeddingSettings). Its application narrows to CUDA matmul only; cuDNN must already match or admission refuses before mutation. CPU MKLDNN is untouched. Precision evidence adds the exact CUDA selector under the existing tf32 mapping, with required matching schema validation in candidate and SAM and propagation through embedding results. Historical three-key precision evidence becomes unqualified; all implementation hash scopes including resources/config/contracts are stale (enumerated below). No artifact/evidence pins are edited. All other model/provider/path/resource/inference/lifecycle settings are unchanged.

## Completion report

### Research evidence

Paths below are relative to canonical `.venv/Lib/site-packages/torch/`; installed version 2.14.0+cu130, inspected 2026-10-08.

| Question | Source and version | Read | Finding | Class |
|---|---|---|---|---|
| Selector universe and inheritance | include/ATen/Context.h:50-56,547-559 | raw | GENERIC/CUDA/MKLDNN; all, matmul, conv, rnn; NONE inherits; cuDNN DEFAULT is internal-only. CUDA matmul has no DEFAULT baseline. | source-verified |
| Global / per-op getters and setters | backends/__init__.py:41-54,63-78,101-119 | raw | Getters delegate to C; public setters accept strings; module setters may be frozen. | source-verified |
| CUDA matmul new and legacy API | backends/cuda/__init__.py:158-160,185-186,190-192,212-213 | raw | Independent new CUDA-matmul selector; legacy boolean API uses separate C calls. | source-verified |
| cuDNN legacy / selectors | backends/cudnn/__init__.py:236-242; backends/cudnn/rnn.py:121-125; include/ATen/Context.h:387-394,499-514,554-559 | raw | Legacy flag and CUDA all/conv/rnn selectors; DEFAULT cannot be represented by a public setter. | source-verified |
| MKLDNN public API | backends/mkldnn/__init__.py:121-129 | raw | all/matmul/conv/rnn; all setter unexpectedly targets generic/all. Scope never calls these setters. | source-verified |
| Broad legacy matmul setter/getter | __init__.py:1911-1984; _C/__init__.pyi:1322-1325,1475-1476 | raw | highest/high/medium route to C; no raw selector getter or DEFAULT restoration API is exposed in installed signatures. | source-verified |
| Effective getters hide inherited state | Fresh CPU Torch experiments, no kernels/models/GPU | raw outputs | Global tf32 makes NONE children read tf32. DEFAULT cuDNN reads tf32. Setting `default` raises Unknown precision. Therefore parent-explicit CUDA baselines and cuDNN mutation are refused. | experiment |
| Mutation footprint / legacy mode | Fresh CPU experiments | raw outputs | New CUDA selector changes only CUDA matmul; restoring it preserves legacy MEDIUM and MKLDNN BF16. Legacy getters can refuse while new CUDA policy differs from CPU; scope reads new CUDA selector instead. | experiment |

### Design as built

- Write allowlist: only `torch.backends.cuda.matmul.fp32_precision`; `none`, `ieee`, `tf32` are capture/restoration values. Active policy is explicitly `ieee` or `tf32`. Neither legacy setter nor the broad matmul setter is used; legacy highest/high/medium storage is preserved.
- Require generic/all and CUDA/all parents to read `none` before any write: with these parents neutral, installed CUDA-matmul getters distinguish raw inheritance from explicit selection. A parent override cannot be captured exactly and refuses. Missing/unknown selector APIs refuse.
- cuDNN legacy flag, conv/rnn, global/backend parents and all MKLDNN selectors are read-only observations. cuDNN must already match the requested policy. DEFAULT is never normalized or written. Pristine Torch 2.14 admits true and refuses false before mutation; an explicitly matching cuDNN baseline admits both policies. No automatic setup mutation is added.
- Same-policy/same-Torch users overlap; conflicting users refuse. Backend reads finish before counting/publishing a lease, closing the self-review entry-read failure window. Each exit (including BaseException/CancelledError and non-last users) validates observations, environment and emitted evidence; last-user cleanup restores the captured CUDA selector and read-checks the baseline. Foreign drift is refused, never overwritten outside the write set. Restore failures surface as errors, not successful completion.
- `cuda_matmul_allow_tf32` is the boolean derived from the observed new selector while active; the legacy CUDA getter can itself refuse mixed CPU/CUDA policy in 2.14. `cuda_matmul_fp32_tf32` records that declared selector explicitly (false = ieee, true = tf32). `cpu_mkldnn_untouched` is required true. All five keys are strict booleans and must exactly match `configured_tf32`; historical three-key evidence refuses.
- Both embedding backends already retain `dict(tf32)`, so their production files need no edit. Candidate/SAM validators share the strict allowlist. Test fixtures gain the required fields and selector surface; real CPU tensor tests explicitly configure test-owned cuDNN baselines, separate from pristine-process probes.
- YAML merged-key classification checks the node's string tag before set membership; malformed compound keys reach ConstructorError -> ConfigurationError. Physical non-precision duplicates remain refused; unrelated merge overrides remain supported.

Pre-mortem input: the user's triaged class catalogue and both completed independent delta reviews. No new delegation or independent-review claim is made; PM owns fresh reviews for this redesign.

### Finding-to-test table

| Finding / class | Tracked regression / sibling sweep |
|---|---|
| R2-S1, inherited-state loss | `test_fresh_process_exact_restore_and_later_global_control`: pristine, inherited, explicit IEEE, highest/high/medium and independent CPU BF16; false/true; normal and CancelledError; compare full before/after plus later global IEEE/TF32 with fresh unscoped controls. Pristine false is asserted refused with zero writes. `test_fresh_process_exception_nested_and_last_concurrent_user`: exception, nested and overlapping last-user closure under both policies; worker exits last after main releases. |
| R2-S1, unsupported capture/restoration | Parent override and split cuDNN baselines refuse before mutation; missing selector refuses; ignored restore setter raises. Sweep generic/CUDA parents, all CUDA operations, all MKLDNN operations, old/new APIs and partial entry failures. |
| R2-S2, CPU/evidence omission | Fresh probes assert MKLDNN all/matmul/conv/rnn untouched inside/after; CPU BF16 retained. Selector-drift tests cover CUDA, CPU, cuDNN and generic parent under false/true and cancellation; same-policy joining drifted CPU work refuses. Candidate/SAM tests delete and contradict every field, add unknown fields, and property-test the closed evidence allowlist. Both embedding result dictionaries are checked against the same mapping. |
| Claude P3-1, compound merged YAML key | `test_unhashable_merged_key_is_configuration_error`: inline merge, anchored merge, sequence and mapping keys, compound keys next to precision fields. File loader must raise ConfigurationError, not TypeError. |
| Claude P3-2, physical non-precision duplicates | `test_nonprecision_physical_duplicates_refuse`: host/timeout/workers/seed; physical, anchored and aliased forms. `test_unrelated_merge_override_remains_supported`: property over non-precision keys and values. |
| Claude P3-3, as-built semantics | N065 and index describe declared CUDA-only write set, exact inheritance restoration, unchanged CPU/legacy state, evidence shape and default false refusal. |
| Self-review, unpublished lease leak | `test_no_backend_read_occurs_after_counting_an_unpublished_lease`: getter fault cannot abandon a counted lease before yield. `test_evidence_construction_failure_rolls_back_before_admission`: ordinary error and CancelledError during metadata construction restore the owned write before registration. Original windows source-reasoned; regressions verify the final contract. |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Requested policy | Existing editor.local/local_services, segmentation, knowledge.embedding.allow_tf32 -> ManagedEmbeddingSettings | Strict bool and existing device/dtype rules unchanged | Existing service/dev/H200 profiles unchanged; N065 application limit | Both policies in fresh probes and evidence tests; invalid bool prior tests | configurable |
| Active CUDA selector | Same policy -> cuda.matmul.fp32_precision | Explicit ieee/tf32, complete snapshot readback | N065; no hidden material default | Both policies, explicit/inherited/mode baselines; broad-setter mutant | configurable (policy); protocol-bound (Torch selector spellings) |
| Raw inheritance capture | Global and CUDA-all parents must be none | Unknown/missing or effective-only baseline refuses before mutation | N065 | Parent/split/missing-selector refusals; inherited-state mutant | safety-bound (exact capture); protocol-bound (hierarchy) |
| CUDA restoration | Captured raw CUDA selector | Restore/read-check on all terminal exits and last-user closure | N065 | Normal, exception, cancellation, nested/concurrent controls; ignored setter | safety-bound |
| cuDNN policy | Existing requested policy; observed flag and conv/rnn | Already matching required; read-only and stable through exit | N065, pristine false refusal explicit | Both configured policies; split/default refusal; cuDNN drift | configurable (requested); safety-bound (no unrestorable mutation) |
| CPU MKLDNN selectors | Ambient all/matmul/conv/rnn observations; no CPU setting added | No scope write; changed observations refuse | N065 CUDA-only scope | Fresh-process untouched/BF16 probes; CPU drift normal/cancel; CPU-capture mutant | safety-bound (write exclusion); protocol-bound (observations) |
| Evidence CUDA selector | tf32.cuda_matmul_fp32_tf32 | Required strict bool; equals requested/new selector, uniquely IEEE/TF32 | N065 precision schema; expected provenance examples use null | Candidate/SAM missing/opposite/unknown and property | protocol-bound |
| Evidence CPU semantics | tf32.cpu_mkldnn_untouched | Required strict true; exit observation guards assertion | N065 | Missing/false refused by both validators; CPU drift | safety-bound (assertion); protocol-bound (field) |
| Existing three TF32 observations | Candidate execution_precision.tf32; SamProvenance.tf32; embedding result tf32 | Exact five-key mapping; original three flags match requested | N065; profiles unchanged | Both policy overrides; all-field omission/contradiction and embedding result retention | protocol-bound |
| Environment stability | Existing TORCH_ALLOW_TF32_CUBLAS_OVERRIDE / NVIDIA_TF32_OVERRIDE | Existing conservative values/rules; now checked on exceptional exits too | N065; no environment rewriting | Existing override matrix; exit-change regression; cancellation drift | safety-bound |
| Scope users / lock lifetime | Process-global shared scope, no configuration change | Same policy/object admission; first/last owner rollback/readback | N065 | Nested/concurrent/refusal and entry-failure tests | safety-bound |
| YAML merged-key classification | UniqueKeySafeLoader -> load_runtime_settings | String tag checked before set membership; constructor errors wrapped | All existing profiles unchanged | Compound inline/anchored merge regressions; guard mutant | protocol-bound (YAML tag); safety-bound (one meaning) |
| Non-precision duplicates | Existing physical-key uniqueness | No runtime change; regression completes prior coverage | All profiles; ordinary unrelated merge override preserved | Four keys x three forms plus merge-override property; uniqueness mutant | safety-bound (uniqueness); test-only (sample keys/values) |
| Test baseline / doubles | Tests only, tests/support/precision.py | Explicit configured cuDNN baseline and full selector surface | Labelled CPU tensor/selector fixtures | Default process refusal tested separately; both policies | test-only |

Literal sweep: runtime selector/field/tag strings are protocol-bound; exact capture, CPU exclusion, matching admission, strict true assertion, zero/last-user accounting and drift/restore refusal are safety-bound. User policy remains configurable. New fixture pins, sample geometry, probe cases, bounded subprocess waits and synthetic states are test-only. No artifact identity/deployment/resource/model/geometry/inference/retry/deadline/path/idle default is changed; prior accepted audit rows apply. No retained literal is classified defect.

Stale evidence: exact direct intersections are in `reports/stale-scopes.json`: gemini-reference, flux-http, qwen-http, served and capacity-one bind all four changed runtime files; qwen-service, flux-service and sdxl-service bind editor_contracts.py. Leaf qwen/flux/sdxl base file tuples are unchanged, but their composing HTTP/served evidence is stale. SAM precision provenance and operator-supplied external expectations require the two new fields. Embedding role/threshold/E3 qualification needs fresh runtime evidence even where an older narrow hash tuple omitted resources.py. Pins are not rewritten; live requalification is not_run.

### Checks, mutants, not_run and residuals

Evidence root: [reports](../.tmp/prec-a2/reports/). Every process was joined; no worker crash/access violation/hang was observed. Commands use canonical `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B -s -X faulthandler`, disabled user site/bytecode, worktree/copy source-origin assertions and forward-slash `PYTHONPATH` / pytest `-o pythonpath`; TEMP/TMP/basetemp/cache/Hypothesis paths are task-local. At most two pytest workers; mutants run serially without xdist. Interpreter/pip proof: `origin.txt` (pip 25.0.1). Raw installed API lines: `torch-source.txt`.

| Check / evidence class | Actual result / report |
|---|---|
| Requested broad delta/importer selection (101 files: `rg -l 'resources\|sam3_contracts\|qwen_embedding_backend\|embedding_gemma2_backend\|TorchExecutionPrecision\|RawCandidateProvenance\|editor_contracts' tests/unit tests/integration`, plus config/hash-scope tests; explore profile, `-n 2`) / unit, mock_contract, property, CPU selector probes | 8579 passed, 35 failed, 28 skipped, 1 teardown error, 1667.54 s. Eight delta fixture failures subsequently fixed; 17 missing-venv failures; ten unchanged failures plus unchanged teardown error below. `selected.txt`, `selected-files.json`, `commands-selected.json`. |
| Admission-bookkeeping delta: every resource importer (30 files), plus changed loader/embedding/SAM fixture files (35 total), explore, `-n 2` / same classes | 2151 passed, 1 unchanged failure, 2 skipped, 820.94 s. `resources-final.txt`, `resources-final-files.json`, `commands-resources-final.json`. The one failure is unchanged Qwen provenance serialization, reproduced at HEAD. Last metadata-construction rollback extension is covered separately below; positive policy/evidence behavior is unchanged. |
| Last metadata-construction rollback delta: A2, precision/fix-round, Qwen/Gemma backend, SAM adapter and resources tests, explore, `-n 2` / unit, mock_contract, property, CPU selectors | **369 passed**, 1 warning, 111.42 s, final runtime bytes. `admission-last.txt`. Command: canonical Python `-B -s -X faulthandler -m pytest tests/unit/test_r3_precision_a2.py tests/unit/test_r3_precision.py tests/unit/test_r3_precision_fix1.py tests/unit/test_qwen_embedding_backend.py tests/unit/test_embedding_gemma2_backend.py tests/unit/test_sam3_adapter.py tests/unit/test_resources.py -o pythonpath=<worktree>/src -o cache_dir=.tmp/prec-a2/cache-admission-last --basetemp=.tmp/prec-a2/basetemp-admission-last -n 2 --hypothesis-profile=explore -q`; TEMP/TMP/Hypothesis below prec-a2. |
| Final corrected YAML boundary + strengthened last-worker/global-control probes / unit and CPU selector only | 11 passed, 15.07 s. `last-delta.txt`, `last-commands.json`. |
| Copied unchanged reviewer harnesses / CPU selectors only | 16 fresh children completed, no crash. False pristine baseline refused unchanged; true and supported new/medium baselines restore; CPU drift refused. `reused-probes.json`. Earlier source bytes differ only in later admission bookkeeping; final tracked probes verify final source. |
| Copied HEAD control (ab4fedd) / unit, mock_contract, property | 12 passed, 10 failed, 1 identical teardown error, 9.79 s. `head-controls.txt/json`. Initial incomplete copy omitted config assets; that invalid control is retained separately, not acceptance evidence. |
| Copied-tree mutation baseline / unit and CPU selectors | 39 passed, 26 deliberately deselected, 10.33 s; corrected YAML baseline 5 passed. `mutant-baseline.txt`, `M6-corrected-baseline.txt`. |
| Six targeted mutants / mutation | All killed, target/replacement/source hash/failure nodes in `mutants.json`. M1 inherited NONE -> IEEE normalization; M2 omit CPU matmul capture; M3 bypass candidate precision validation; M4 broad matmul setter; M5 disable physical uniqueness; M6 remove YAML node-tag guard. M1-M5 not replayed; targets unchanged by final metadata rollback extension. Initial M6 survived because the test wrote outside approved configs; corrected test now asserts ConstructorError cause and kills M6 with the exact original raw TypeError in both inline compound-key forms (2 failed, 3 passed). |
| Ruff `check src tests scripts --cache-dir .tmp/prec-a2/ruff-cache` / static | `All checks passed!` Final source/tests checked. |
| Ruff `format --check src tests scripts --cache-dir .tmp/prec-a2/ruff-cache` / static | Exact output: **`497 files already formatted`**; exit 0. |
| Mypy `--cache-dir .tmp/prec-a2/mypy-cache` / static | Exact output: `Success: no issues found in 183 source files`; exit 0. Initial output `mypy.txt`, final metadata-rollback source rechecked with the same exact output. |
| Diff/LF/hash-scope review / static | Scoped `git diff --check` clean; four runtime files LF-only and hashed in `runtime-freeze.json`; hash-scope tests included in broad and resource selections. |

The initial development run (52 failed, 238 passed) identified incomplete selector/precision fixtures and an incorrect new-test call signature; it is not final evidence (`new-initial.txt`). Mutation exposed a second test issue: ConfigurationError was caused by an unapproved file location, so the test now uses `configs/` and asserts the YAML exception cause. Prevention: verify refusal provenance, not just its outer error type; PM may fold this into lessons at acceptance.

**not_run:**

- All **30 SAM** child/runtime nodes and **17 additional editor/launcher** nodes are enumerated with reasons in `not-run-environment.json`: no worktree `.venv`; SAM child would import main source; root-owned editor launcher executable absent. No venv, junction or source/ownership workaround created. Recheck once on integrated main with the correct child origin.
- Broad selection's **28 skipped** instances and final resource selection's **2 skipped** instances: exact file/line/count/reason in `skip-reasons.txt` (unavailable OS/native capability and existing skip conditions); never treated as passes.
- Mutation baseline's **26 deselected** nodes: unrelated baseline combinations, not mutation target selection; their ordinary delta coverage is in the other test runs. Author prior-attempt/unchanged mutant replays and M1-M5 reruns are not_run, no changed target/test requiring them.
- Full suite/CI, Linux, GPU/model/provider/network inference, quality, performance, selected WeeLLM qualification and fresh live role/threshold/service qualification: not_run, outside authorization/environment. No new claim is made from source inspection or doubles.

**Residuals, proven unchanged at HEAD (do not rework accepted code):**

| Class / nodes | Observed result / source |
|---|---|
| Qwen default provenance serialization: `test_qwen_condition_size.py::test_default_provenance_bytes_omit_optional_geometry_and_source_hash` | `TypeError: Object of type TorchExecutionPrecision is not JSON serializable`; same at HEAD. |
| Placement deadline fixture: seven failing nodes in `test_support_deadline_completion.py` (exact names in HEAD report) | Placement returns before the combine-mask clock hook; observed 100.0 instead of requested tail clock; property replay fails on placement. Same at HEAD; audit-plan refusal path appears in the trace. |
| SDXL transport fixtures: two `test_images_edit_transport.py` SDXL nodes | Selected snapshot/manifest binding unavailable in the fixture, before numerical scope. Same at HEAD. No artifact-verification bypass added. |
| GPU lease test teardown: `test_gpu_lease.py::test_sam_service_keeps_the_lease_when_unload_fails` | Test deliberately retains lease after failed unload/close, then fixture deletion hits WinError 32 on `gpu-6.lock`. Same at HEAD. Processes ended, owned leftover directory cleaned after handle closure; error retained, not retried away. |
| Pristine false / parent overrides | Intentional fail-closed unsupported baseline, not a claimed working deployment. Default-false profiles require a matching, separately owned cuDNN baseline before scope; PM must review this operational prerequisite before qualification. |

Self-review covered correctness/API/capture/write set, every terminal and admission path, concurrency, parser siblings, strict evidence binding, every audit row/literal, callers, stale hashes, platform limits, cleanup, scope/security and N065. No independent-review claim. No PM-owned file, model pin, dependency, artifact, Git metadata or accepted runtime path outside the precision/YAML delta was changed.

Cleanup: all journaled copied sources, mutants, basetemps, redirected temp, tool caches and the exact test-owned lease-teardown leftover were removed without traversing links/junctions. `cleanup.json` records **739,422,800 logical bytes** reclaimed; only cited small reports/reproduction harnesses remain under prec-a2. All started runners/probe children were joined; none remains running. Final source hashes supersede earlier mutation/probe source hashes; the six mutation targets themselves are unchanged by the last metadata-construction rollback extension.

### Exact file list for one PM commit

Exact list (33 files), also `commit-paths.txt`; PM stages/commits. Branch `r3-prec-20261008`, HEAD remains `ab4fedd9767545b7822ae198b63a69dec494723e`; no commit/push attempted.

```text
docs/note/N065-explicit-model-precision.md
docs/note/README.md
src/image_correction/config.py
src/image_correction/editor_contracts.py
src/image_correction/resources.py
src/image_correction/sam3_contracts.py
tasks/R3_PREC_A2_TASK.md
tests/fixtures/precision_selector_probe.py
tests/fixtures/sam3_worker_fixture.py
tests/integration/test_sam3_asgi_service.py
tests/support/precision.py
tests/unit/test_b3_cluster_smoke.py
tests/unit/test_correction_review_operator.py
tests/unit/test_editor_safetensors.py
tests/unit/test_editor_smoke.py
tests/unit/test_embedding_gemma2_backend.py
tests/unit/test_flux2_editor.py
tests/unit/test_flux2_multireference.py
tests/unit/test_images_edit_transport.py
tests/unit/test_local_editor.py
tests/unit/test_qwen21_editor.py
tests/unit/test_qwen_embedding_backend.py
tests/unit/test_r3_precision.py
tests/unit/test_r3_precision_a2.py
tests/unit/test_r3_precision_fix1.py
tests/unit/test_reviewed_fork.py
tests/unit/test_sam3_adapter.py
tests/unit/test_sam3_client.py
tests/unit/test_sam3_parity.py
tests/unit/test_sam3_service.py
tests/unit/test_sam3_smoke.py
tests/unit/test_sam3_worker.py
tests/unit/test_support_assembly.py
```

## Handoff

- **Current status:** REVIEWING; implementation and bounded CPU/source checks complete, uncommitted; broad suite has proven unchanged residuals and environment blockers.
- **What was already done:** R2-S1/S2 and Claude P3-1..3 redesigned/fixed with capture/readback, CUDA-only evidence, CPU preservation/drift checks, YAML regressions, six killed mutants, full audit and N065. Static checks clean; final changed-path checks pass apart from the proven unchanged Qwen failure.
- **What the next agent must do:** Fresh high-risk reviews of this delta, triage operational cuDNN prerequisite and unchanged residuals, integrate under PM ownership, run 47 blocked nodes on main with child-origin proof, then regenerate stale qualification.
- **What must not be repeated:** Accepted runtime work, the broad run for unchanged bytes, M1-M5 or prior-attempt mutants, fabricated evidence pins, broad/inheriting-state normalization setters, GPU/model/provider calls, or a venv/junction/source-guard workaround.

# Agent brief footer (append verbatim to every brief; decision 183)

Rules that agents most often break. Breaking one fails the handoff.

1. **Environment:** project `.venv` only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `pytest -o pythonpath` set to your worktree `src` with forward slashes; assert the `image_correction` import origin first; pytest `-n` at most 2; basetemp, `TEMP` and `TMP` under `<worktree>/.tmp/<task>/`. No installs, GPU, model loading, downloads, provider or network calls unless the brief allows them.
2. **Never** open, list, search, copy or print `.secrets/`; never run Git commands that write `.git` (the PM stages and commits); never edit PM-owned files (`tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/DECISIONS_INDEX.md`).
3. **Do not assume.** Verify every library behaviour, default and file claim against installed source or a primary document and cite it; label anything unverified as an assumption. If the brief is ambiguous about product semantics, permissions or model identity, stop and report the question instead of guessing.
4. **Report truthfully:** quote the exact output of `ruff format --check`; list every test and mutant not run as `not_run` with a reason; never describe a test double as live evidence.
5. **Mutants and probes** run on a copied source tree under your scratch directory, never in place (another agent may be reading the worktree).
6. **Subprocess and multi-process tests** enable `faulthandler`; a worker crash, access violation or hang is a finding to diagnose and report, never ignored or retried away.
7. **Leave nothing running:** stop every server, worker, test runner and background command you started; no detached processes after your reply.
8. **Clean up** your own scratch before the handoff, keeping only small reports the handoff cites; never recurse through links or junctions.
9. **Configuration:** no hardcoded deployment or user choice; every new or changed setting is validated, in the relevant example or profile, and has an override and a refusal test; classify every retained literal.

One-line form for Gemini prompts (agy accepts one line without double quotes):

Rules: work and read only inside your workspace; no subagents, file explorers, web, URL or network tools, read the exact files the task names and finish in this one session; never read or mention any .secrets path; run no commands unless the task says so; do not assume - cite the file or primary source for every claim and label anything unverified as an assumption; report truthfully and list what you could not check; leave nothing running.
