> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Attempt 2 fix round 1 — merged first-review findings

### Configuration impact (before runtime edits)

Existing `allow_tf32` remains the policy setting. Add a preflight rule: every Torch route hosted in one owned process must select the same strict boolean before Torch/model loading; independent workers may select different policies. No new deployment field or material default is needed. Actual worker/server/CLI entrypoints initialize a verified, process-lifetime cuDNN op baseline once; library use without ownership refuses with `unsupported_precision_baseline`. Scope writes remain CUDA-matmul-only. Ownership evidence adds a closed `precision_owner` record (schema, PID, nonce, entrypoint, policy) to managed execution/response/service metadata, distinct from configuration-derived expected identities. Actual managed evidence with environment observations requires the marker; configuration-only/external unknown observations remain explicitly unknown. Existing profiles retain their declared false policy, and true overrides require fresh qualification.

Affected paths: resources; real worker/server/CLI entrypoints and direct owned smoke entrypoints found by caller inventory; precision contracts/consumers; existing examples/operator docs; bounded test fixtures and regression tests. No model/provider/device/resource/geometry/deadline/path/artifact setting changes. All changed implementation scopes are stale; no qualification pins will be rebound.

### Plan and research evidence

1. Replace aggregate cuDNN observations with conv/rnn selectors; establish and read back owned baselines before model imports. Enumerate actual entrypoints and policy sets.
2. Bind evidence to private immutable scope policy/state; retain legacy matmul observations and verify them after restoring the owned selector. Enclose mutation/publication/release in an idempotent rollback lifetime.
3. Add production-shaped fresh-process entrypoint tests, complete-policy swaps, legacy setter siblings, one-shot interruption boundaries and the three missing Claude guard regressions. Run delta tests serially, targeted copied-tree mutants, then changed-file static checks.
4. Update N065/config operator wording, stale scopes and row-by-row audit; clean owned scratch and hand off without Git writes.

Research reused and rechecked: Torch 2.14.0+cu130 `Context.h:382-394,499-559`, CUDA backend separate legacy/new C entrypoints, op-qualified cuDNN selectors and effective inheritance; Python 3.12.10 logging extra aliases/contextmanager before-yield lifetime. Both committed first reviews are the class catalogue. Installed APIs/CPU selector experiments establish available behavior; no GPU/model/provider/network qualification is inferred.

Sol acceptance conditions applied verbatim:

- Fix F2 first if initialization uses new op selectors. Do not make the aggregate getter the authority for an otherwise valid per-op baseline.
- Enumerate each actual project-owned entrypoint and preflight every policy it may execute. A CLI hosting SAM and editors with different policies must explicitly refuse that topology or use separate owned processes; do not discover the second-policy conflict after loading a model.
- An ownership marker must originate from verified initialization, remain bound to the Torch object/process/policy, and be included in the closed evidence schema and hash scopes. Logging an unverified boolean is insufficient.
- Define one policy per process as validated configuration behavior; existing service configurations do not automatically prove that mixed-policy in-process routes remain supported.
- Keep baseline initialization out of library scopes. No restoration of the cuDNN DEFAULT sentinel and no broad matmul setter workaround. This design resolves F1/F2 but does not itself resolve S1/S2/S3.

### Fix result and sibling sweep

This section supersedes the earlier A2 operational prerequisite and review failures; earlier check tables are historical. Fix base: `f1e2cd22517861f1d92e321edb1d6c4eafee45e7`. No commit or qualification pin change.

| Class | Final change / sibling sweep | Evidence |
|---|---|---|
| F1/F2: owned startup and uncapturable aggregate | Op-qualified conv/rnn baseline initialization, permanent for the process; readback includes unchanged parents, CUDA and independent legacy mode. Verified private PID/Torch/policy/nonce owner; idempotent same policy, second/mixed/late/poisoned/unowned refusal. No test entrypoint in the production vocabulary. | Fresh pristine Torch false/true; actual entrypoint startup with labelled downstream stops, no autouse baseline. M6/M7 killed. |
| S1: self-authorizing evidence / aliasing | Compare the complete evidence to the private admitted policy/snapshot on every exit; logs get detached flags/environment/owner. Managed editor/SAM observations require a closed matching owner; config-only/unknown external identities remain unknown. | Whole-policy substitutions, logging alias, malformed fields/extra keys/wrong PID/Torch, typed consumer tests, explore property. M1 killed. |
| S2: independent state omitted | Capture readable legacy matmul mode before mutation; record active observation and compare full restored snapshot. No broad setter. Unknown baseline refuses before mutation; unreadable active legacy state refuses joining. | Legacy same-policy setter from medium, false controls, original mode restoration, CPU BF16 and parent siblings. M2 killed. |
| S3: interruption lifetime | Outer cleanup envelope precedes publication/write; per-user tokens retain restoration authority. Idempotent first/last cleanup retries a one-shot interruption; failed exact restoration poisons admission. | Sixteen fresh interruption cases: baseline/Torch/token/publication/admission and restore/discard/count boundaries, both policies. M8 killed. |
| F3: guards unprotected | Non-last exits validate; joining drift refuses before the body; generic, CUDA/all and MKLDNN/all parents refuse before writes. Tests restore injected drift before outer cleanup so a mutant cannot be killed by the wrong assertion. | M3: DID NOT RAISE; M4: body entered; M5: CUDA/CPU parent admission. All killed. |
| F4 / evidence freshness | README/N065 now describe permanent owned cuDNN and CUDA-only restoration. Raw SDXL child/base and FLUX generation/aggregate evidence retain closed ownership. Consumers bind configured policy; runners bind spawned PID. Leaf ownership/schema dependencies are hashed. | Leaf hash changes, qualification opposite-policy refusal, complete/distinct transient owner arrays, enclosing scope checks. M9/M10 killed. |

### Actual startup inventory

| Process entry / owner kind | Configured policy / preflight |
|---|---|
| `sam3_worker.main` / `sam3_worker` | Trusted validated adapter policy, before Torch/model load. |
| `editor_worker.main` / `editor_worker` | Trusted validated selected backend policy, before Torch/model load. |
| `embedding_server.serve_managed_embedding_service` / `embedding_server` | Managed embedding policy, before composition/model imports. |
| `knowledge_server.serve_curator_service` / `knowledge_server` | Owned embedding policy only when its feature set is enabled, before composition. |
| `cli.main` / `cli` | Confirmed in-process embedding smoke; other compute routes delegate to their owned server/qualification entry or separate worker. Artifact bootstrap only verifies/acquires bytes and has no numerical scope. |
| `embedding_live_smoke.run_managed_embedding_live_smoke` / `embedding_live_smoke` | Validated managed embedding, before artifact verifier/model imports. |
| `managed_service_server.serve_editor_service` / `editor_server` | Validated selected service binding, before security/composition/model-class preflight. It serves one selected route; ambiguous bindings refuse. |
| `editor_smoke._run_child`, `flux2_smoke._run_child` / corresponding smoke kinds | Validated child backend before runtime/model imports; source/venv guards remain intact. |
| SDXL base/service qualification parents / `editor_qualification` | Selected validated local policy before resource/model-class preflight. |
| FLUX base/service qualification parents / `flux2_qualification` | Same; workers initialize separately. |
| Qwen base/service/HTTP qualification wrappers / `qwen21_qualification` | Selected validated local/route policy before qualification environment/model-class preflight. |

Each process executes one policy; the helper rejects a mixed policy collection before importing Torch and a second policy before another model callback. Separate workers/listeners have independent PIDs and nonces. No new configuration field: existing strict `allow_tf32` selects the lifetime rule. No baseline initialization inside `torch_tf32_scope`; no cuDNN/default/broad-matmul restoration.

### Research evidence

| Primary source / version | Finding / raw or summary | Class |
|---|---|---|
| Installed Torch 2.14.0+cu130: `backends/cudnn/__init__.py:236-242`, `cudnn/rnn.py:121-127`, `backends/__init__.py:63-78,101-119` | Conv/rnn op selectors and CUDA/all parent; setters/getters are available. Aggregate legacy getter is not the authority. Rechecked installed source. | Installed source + CPU selector tests |
| Same Torch: `backends/cuda/__init__.py:185-186,212-213`; `include/ATen/Context.h:382-394,499-559` | Legacy/new matmul entrypoints are separate; exact capture includes legacy state and effective inheritance. DEFAULT is not a public restoration value. | Installed source; committed reviews reused |
| Same Torch: `__init__.py:1980-1984`; fresh `normal`, `legacy`, `unobservable_overlap` cases | Independent C getter; mixed new/legacy diagnostics can be unreadable in true scopes. Only the verified diagnostic prefix is classified as active unreadability; baseline unreadability refuses. False/high overlap is actually readable. | Installed source + fresh CPU selectors; no CUDA kernels |
| Python 3.12.10 contextmanager/logging; actual one-shot trace and logging tests | Cleanup must enclose pre-yield publication and last-user removal; logging extras can alias dictionaries. | Source reused + labelled fault injection |
| Actual callsites / profiles / hash declarations in this delta | Parent model-class preflight and owned compute entrypoints enumerated above; all changed settings retain profile declarations. No third-party model API/parameter/dependency change. | Project source/static |

### Configuration audit

| Value / path | Validation | Example/profile | Override/refusal test | Literal class |
|---|---|---|---|---|
| Existing `segmentation.allow_tf32` | Strict bool; trusted worker config | dev, linux-h200, SAM service profiles: false | Worker fresh false/true definitions; integrated run blocked below | configurable |
| Existing `editor.local.allow_tf32`, `local_services.<id>.allow_tf32` | Strict bool; selected route/service binding | dev, SDXL/FLUX/Qwen examples and services: false | Fresh listener/base/service/Qwen HTTP variants false/true; worker definitions; mixed/second-policy refusal | configurable |
| Existing `knowledge.embedding.allow_tf32` | Strict bool; enabled managed route | dev, managed embedding/knowledge profiles: false | Fresh embedding/knowledge/CLI/direct smoke false/true; repeated hosts refuse before callback | configurable |
| One policy / process, idempotent startup, no restoration | Strict policy tuple; PID/Torch identity, early initialization, poisoned-state refusal | No new field/default; uses the declared policies above | Mixed before import; both orders of second policy; detached marker/wrong PID/Torch | safety-bound |
| cuDNN conv/rnn baseline; CUDA-only scope write | Op readback and full unchanged-state comparison | Policy selects IEEE/TF32; no hidden user choice | Pristine both policies, IEEE baseline, CUDA/CPU parent sweeps; M5-M7 | configurable policy; protocol-bound selector spellings; safety-bound write set |
| Raw parents, CPU selectors, independent legacy mode / active observability | Closed selector/mode values; before-write capture; exact restored snapshot; opaque join refusal | Existing dtype/BF16 choices unchanged; incompatible ambient state refuses | Legacy medium setter/control, restoration, CPU drift/BF16, overlap; M2 | protocol-bound vocabulary; safety-bound capture |
| `precision_owner` (schema/PID/policy/nonce/entrypoint) | Complete closed keys, strict PID/bool, lowercase 32 hex, actual startup origin | Actual managed evidence; config/external unknown is None | Typed editor/SAM schemas, malformed/missing/extra fields, process/Torch mismatch, property | protocol-bound schema/UUID length; safety-bound binding |
| Qualification owner / ordered per-call owners | Closed markers; complete/distinct transient owners; configured-policy and spawned-PID binding | Generated SDXL/FLUX child and qualification reports | Array siblings and opposite-policy consumer regression; PID runner comparison source-reviewed; native runs blocked | protocol-bound fields; safety-bound binding |
| Existing five TF32 flags and two environment observations | Strict complete equality; bound to immutable admission; stable through exit; log copies | Actual evidence; declared expected identities remain separate | Complete swap, logging aliases, environment refusal matrix/property, non-last/join drift; M1/M3/M4 | protocol-bound keys/names; safety-bound equality |
| User count/token/first-last/poison/retry | Idempotent owned cleanup, no await in scope | No worker/concurrency/timeout/resource setting change | Sixteen one-shot boundaries + old overlap/failure tests; M8 | safety-bound |
| Public precision refusal code and IPC allowlists | `unsupported_precision_baseline` preserved through loaders/adapters/workers | Existing APIs; no deployment default | Unowned loader before Transformers/meta preflight; worker protocol tests and source allowlist sweep | protocol-bound code; safety-bound refusal |
| Implementation hash file lists | Ownership helper/schema in leaf and enclosing scopes | Existing artifact identities and qualification pins unchanged | Hash dependency tests and full closure tests; M9/M10 | protocol-bound scope lists; artifact-bound existing pins |
| Other configuration dimensions | No model/family/variant/task/format/provider/path/device/dtype/budget/workers/geometry/steps/guidance/strength/seed/retry/deadline/cache/temp/output/idle change | Existing validated profiles retained | Delta caller/configuration tests; no new override needed | configurable unchanged; artifact-bound unchanged identities |
| Test markers/getters/stops/paths/timeouts/case values | Only labelled unit fixtures or fresh-process downstream stops; no startup prerequisite supplied | No production test entrypoint or fixture fallback | New production-shaped module excluded from old ownership autouse; children run without pytest fixtures | test-only |

No retained changed-path literal is an unclassified deployment choice. The policy is configurable; marker/selector/error/hash vocabulary is protocol-bound; exact capture, closed binding and cleanup rules are safety-bound; immutable existing artifact pins are artifact-bound; synthetic values are test-only.

### Checks and limits

All commands used canonical project Python `-B -s -X faulthandler`, disabled user site/bytecode, forward-slash source `PYTHONPATH` and pytest `-o pythonpath`, owned TEMP/TMP/Hypothesis/cache/basetemp, direct Codex slot exception, serial test commands and at most two workers. Origin was asserted in the worktree and fresh children; copied mutation runs have explicit origin controls. No model weights, downloads, network/provider calls, installs or GPU compute. Mypy follows the repository's runtime-only file scope (`pyproject.toml:57`).

Reports: [.tmp/prec-a2-fix1/reports](../.tmp/prec-a2-fix1/reports). Exact command selections/options for mutation runs are in `mutants.json`, `leaf-mutants.json` and `qualification-final-mutant.json`; executed focused test file/node selections are the named test classes above and the check rows below. Common pytest options: `-n 2 -q --tb=short`, `--hypothesis-profile=explore` for precision/property selections; copied mutants use `-n 0`.

| Check / report | Result and scope |
|---|---|
| New merged regressions plus Qwen failed-model allocation node / `new-final.txt` | 66 passed, 8 native-child skips; intermediate source before later ownership artifact/parent additions. |
| Core precision/A2/fix1/resources / `core-final.txt` | 342 passed, 8 skips, one stale test marker failure. That exact environment/schema node passed in the caller selection after changing its test-only entrypoint to the closed production vocabulary. Core functions remain byte-identical; only four new entrypoint identifiers were added later (`core-targets-unchanged.json`). |
| Caller selection / `callers-final.txt` | 210 passed, 5 missing-tokenizer skips; 10 stale-double failures diagnosed below. Includes local/FLUX/Qwen editors, smoke scripts, safetensors load paths, worker wire and server runner nodes. |
| Caller corrections / `caller-corrections.txt`, `remap-double.txt` | 16 passed, one converter-import failure; after explicit converter double, all 4 selected layouts passed. Every original failure covered by the corrected focused nodes. |
| Ownership/hash artifact selection / `owned-hash-artifacts.txt` | 125 passed, 9 skips; one over-restrictive call-order guard failed. Guard now requires complete distinct groups and owner-to-call positions without inventing a canonical report order. |
| Qualification binding / `qualification-binding.txt` | 8 passed: corrected report, aggregation, policy substitution, owner-array siblings. |
| Added parent entrypoints / `parent-entrypoints.txt` | 8 passed: real selected editor listener and SDXL/FLUX/Qwen base entry functions, both policies, no test baseline. |
| Parent caller delta / `parent-callers.txt` | 75 passed; 7 missing-policy-field fixture failures. Includes managed server, both base/service qualifiers, and two Qwen runner nodes. |
| Parent corrections / `parent-corrections.txt` | 15 passed: all seven corrected fixture nodes plus eight fresh SDXL/FLUX/Qwen service and Qwen HTTP startup cases, both policies. |
| Copied mutation controls / `mutant-baseline-origin.txt` | 24 passed, 55 unrelated nodes deselected; exact pristine/legacy/ownership/exit/join/parent/cleanup targets. |
| Ten unique mutants / JSON and individual M1-M10 reports | All killed by intended assertions. M1 complete evidence; M2 legacy observation; M3 non-last validation; M4 join validation; M5 CUDA/CPU parent guard; M6 second policy; M7 aggregate cuDNN getter; M8 release retry; M9 leaf ownership hash; M10 qualifier trusting its own policy. M10 replay justified by new parent initialization: copied final baseline 1 passed and mutant killed. M1-M8 targets/functions unchanged after their run; M9 hash target unchanged. |
| Final Ruff / `ruff-final.txt` | `All checks passed!` on all 41 changed Python files. |
| Final format / `format-final.txt` | Exact output: **`41 files already formatted`**, exit 0. |
| Final mypy / `mypy-final.txt` | `Success: no issues found in 24 source files`, exit 0; changed runtime files, silent unchanged imports. |
| Diff, file scope, runtime freeze | `git diff --check` clean; `runtime-freeze-fix1.json`, `stale-scopes-fix1.json`, `pm-paths.txt`. |

Development failures are not acceptance evidence: initial global logging probe replacement broke pytest/root logging and an xdist worker (1 failed, 24 passed, 21 errors); diagnosed and replaced with only the module binding, not retried away. Initial legacy fixture aggregate getter caused 6 failed/319 passed/98 errors; later delta runs had 3 failed/463 passed then 1 failed/471 passed (incomplete doubles, incorrect trace occurrence, incorrect false/high overlap assumption), all corrected by focused regressions. The caller import stub exposed real Diffusers/TorchAO imports and failed before device-property access because of a test CUDA-device double; the synthetic two-key test now uses an explicit labelled converter and makes no GPU/source-converter qualification claim. Parent fixture failures lacked an existing required policy; no runtime default was added. PowerShell quoting broke one copied-origin `-c` assertion; its 24-pass run is not the accepted mutation control, which was rerun after a file-based origin assertion (24 passes). One leaf baseline filter deselected the M10 control; a separate copied final control passes. Lost transient output from the last small development selection is not counted. Raw retained reports distinguish all failures and skips; lessons updated.

**Stale scopes:** all ten enumerated Qwen base/service/HTTP, served microbatch/capacity-one, FLUX HTTP/service, SDXL service, Gemini-reference and embedding-live scopes intersect this runtime delta. SDXL/FLUX base digests also changed and now include ownership/schema code. Embedding role/threshold/E3 and dependent N4/PM evidence must be regenerated against the final integration; those absent PM scripts were not edited. No approved core/hash/config/artifact pin was rebound to make old evidence pass.

**not_run:**

- Eight fresh positive native-child nodes: `test_real_entrypoint_owned_startup_without_test_baseline` for `sam3_worker`, `editor_worker`, `editor_smoke`, `flux2_smoke` x false/true. Canonical venv and source must share the integrated root; this worktree has no `.venv`. No junction, environment/source-guard bypass or test-supplied cuDNN state. Native qualifier PID checks are source-reviewed, not live process evidence here.
- The earlier 30 SAM and 17 editor/launcher environment-blocked nodes remain not_run; exact inventory is the prior A2 `not-run-environment.json`. Five selected pinned-tokenizer tests skip missing local files. One embedding/editor-schema hash combination is intentionally inapplicable; it supplies no test result.
- Remaining unselected test files/nodes, old A2/Claude mutants and unchanged mutant replays are not_run under the delta-only/no-redundancy rule. No consolidated full-suite rerun; acceptance is the bounded passing selections and corrected failing nodes above.
- GPU fp32 CUDA matmul through cuBLAS/cuBLASLt and SDPA inside true scopes (Claude N1), real model/tokenizer/WeeLLM/embedding/SAM/editor inference, hardware fit, numerics, quality, performance, Linux, CI/full suite, network/provider/cloud and refreshed role/threshold/service qualification: not_run, outside authorized CPU scope or unavailable prerequisites. Pristine true nested/overlapping scopes explicitly refuse while active legacy state is unreadable; no serialization/substitution workaround.

### Self-review coverage

| Dimension | Checked / disposition |
|---|---|
| Correctness/API/state capture | Installed source, op-qualified hierarchy, original/active/restored legacy state; no broad setter/default restoration. |
| Edge/failure/interruption | Before-yield publication, all exits, first/last bookkeeping, precise refusal, exact-readback poison; one-shot boundaries covered, repeated interrupts unqualified. |
| Concurrency/nesting | Default-false overlap, conflicting policy, non-last/join drift; true opaque overlap refused before admission. |
| Evidence/closed allowlists | Private admitted policy, detached logs, strict closed marker, wire consumers, qualification policy/PID/call binding; no invented external owner. |
| Entry/lifecycle | Actual processes and model-class preflight parents above; baseline lifetime permanent, scopes synchronous; no started process left detached. |
| Configuration/literals | Every row above; no new setting/material default; profiles unchanged and true override exercised. |
| Hashes/artifacts | Leaf and enclosing ownership dependencies; all stale, no evidence/artifact rebind. |
| Tests/mutation | Delta-only CPU/double/property/fresh selectors; ten killed classes, failed development runs and blocked native nodes separate. |
| Security/platform | No credential access, installs/network/GPU/model weights; canonical environment, source guards retained; Linux/live checks not_run. |
| Docs | F4 corrected in this attempt; N065/index, operator semantics and lessons updated. |

### Fix-round handoff

- **Current status:** REVIEWING; merged classes implemented, bounded CPU/source checks completed; fresh high-risk review and integrated native-child/GPU qualification pending. No independent-review or deployment acceptance claim.
- **What was already done:** F1/F2/S1/S2/S3/F3/F4, producer/consumer and sibling sweeps, actual startup inventory, ten killed mutants, research/audit/hash inventory, changed-file static checks. PM file list: `pm-paths.txt` (46 files).
- **What the next agent must do:** review only this fix delta, integrate under PM ownership, run the eight fresh native-entry definitions and prior 47 blocked nodes with canonical child-origin proof, then regenerate stale qualification and satisfy the true GPU gate before advertising it.
- **What must not be repeated:** full suite/worktree broad replay, unchanged mutants/checks, default normalization, broad matmul setter, artificial startup prerequisites in fresh tests, source/venv workarounds, fabricated ownership/evidence pins, PM-owned/Git writes or unauthorized live work.
- **Cleanup:** only cited small reports remain below `.tmp/prec-a2-fix1/reports`; exact removal counts in `cleanup-fix1.json`. All started test/probe processes and workers completed; no server/model was started.

## Bounded follow-up R1–R5 (2026-10-09)

Scope: only R1–R5 in the complete Opus fix-round review; the PM accepted the preceding chain's fail-closed residuals. Verified ownership, CUDA-only scope restoration and fail-closed admission were already committed.

### Configuration impact

Existing `segmentation.allow_tf32` and reference-child backend `allow_tf32` select the baseline at two additional owned roots. Existing `knowledge.embedding.allow_tf32`, `worker_count` and `device_ids` gain a cross-field refusal: true requires one in-process embedding worker. No new deployment setting or profile default is needed; false retains multiple workers, true retains micro-batching and concurrent admission in one worker. Schemas: `KnowledgeEmbeddingSettings`, `ManagedEmbeddingSettings`; committed profiles remain false/one worker. Entrypoint names are closed protocol vocabulary. Fixture geometry, budgets and dummy paths are test-only.

### Research required before code / Research evidence

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| Ownership inventory and order | `sam3_parity.run_sam3_parity`, `flux2_reference_smoke._child`, HEAD b57092f | raw source | Both construct in-process adapters without startup; initialize from validated policy before construction. | source-verified |
| Embedding overlap capacity | `resources.torch_tf32_scope`, `managed_embeddings.ManagedEmbeddingSettings` and Opus R3 | raw source and review | True overlap refuses when the independent legacy selector is unobservable; reject this known multi-worker topology before composition. | source-verified; prior labelled experiment |
| Native fixture prerequisites | `editor_worker.main`, smoke `_run_child`, `test_local_editor.backend_config`, `test_flux2_smoke._backend` | raw source | Native roots bind source/venv location; complete configs, existing model-path fixtures and >=1 GiB worker RAM are required. | source-verified |
| External precision APIs | N065 and installed Torch 2.14.0+cu130; canonical Python 3.12.10 | existing source research; interpreter output | No new external precision API; use the already verified initializer/scopes. CPU tests do not qualify CUDA compute. | source-verified |

### Completion / Configuration audit

**Current status:** READY for PM delta review in CPU/source scope. No commit.
**What was already done:** R1–R5 implemented; 22 focused tests pass, all eight native harness nodes pass across the first SAM run and corrected six-case run, five mutants killed; lint/format/mypy pass.
**What the next agent must do:** review the delta, integrate, run the eight native nodes unguarded, and retain the N065 GPU gate for true. Requalify stale evidence before advertising the changed implementation.
**What must not be repeated:** full suite, accepted-chain probes/mutants, network/model/GPU work, or reinterpretation of guard/model doubles as live evidence.

| Operational value/behavior | Configuration path / validation | Profile | Override/refusal test | Literal class |
|---|---|---|---|---|
| SAM parity baseline | `segmentation.allow_tf32`, strict existing schema; real `main` delegates to startup before path/adapter callbacks | All existing managed SAM profiles retain false | `test_missing_entrypoint_startup_from_pristine_torch[sam3_parity-{False,True}]` | configurable policy; protocol-bound root name |
| FLUX reference child baseline | Backend `allow_tf32`, strict existing config; startup after validated config, before constructor | Existing FLUX profile retains false; launch uses selected policy | Same test `[flux2_reference_smoke-{False,True}]`, real Windows child with only scratch-project venv-location guard doubled | configurable policy; protocol-bound root name |
| Embedding worker topology | `knowledge.embedding.allow_tf32`, `worker_count`, `device_ids`; both public/internal schemas reject true with multiple in-process workers; constructor and both owned servers check bypassed settings | `dev.yaml`, `services/embedding-gemma2.example.yaml` remain false/one; README table documents true/one | Profile/internal tests cover false/two, true/one, true/two; Hypothesis covers boolean x workers 1–64; both owned startup bypass tests assert precise code before ownership/model composition | configurable values; safety-bound unsupported overlap capacity (refusal, no forced worker override) |
| Refusal identity | `UnsupportedPrecisionTopologyError.code`, `unsupported_precision_topology`; no deployment setting | README and N065 | Startup bypass tests check code; config/internal tests check reason | protocol-bound diagnostic |
| Entry ownership evidence | Closed `PRECISION_ENTRYPOINTS` gains the two verified roots; marker remains process/policy/Torch-bound | No marker supplied by configuration | Fresh scopes read and validate verified marker/PID/policy, exact before/after state | protocol-bound vocabulary/schema |
| Poisoned lifecycle | Existing process poison blocks next scope and startup after exact restoration failure | No setting | `test_restoration_failure_refuses_next_scope_and_startup`, kills MB | safety-bound fail-closed state |
| Fixture paths, budgets, policies, geometry and callbacks | Existing strict configs; complete SDXL helper, >=1 GiB launch RAM, valid tiny FLUX path fixtures/CUDA identity; no CUDA/model callback runs | Test-owned files only | Eight actual worker/child nodes; both policies; correct registry receives `EditorWorkItem` and unloads backend | test-only; RAM floor is existing safety bound |

No model/provider/artifact identity, inference geometry/steps, deadlines, resource budget, directory, batching or deployment default changes in runtime configuration. True retains concurrent admission and one-worker micro-batching; false retains multi-worker execution. The one-worker capacity bound follows the inspected unobservable-selector refusal, not a new deployment preference.

### Bug-class / sibling sweep and self-review coverage

| Dimension / class | Sweep and result |
|---|---|
| Missing owned roots / correctness | Enumerated every `torch_tf32_scope` caller. SAM parity's cached/uncached modes are sequential; reference children run one call. The added startup precedes callbacks; both policies pass from pristine Torch. |
| Concurrent topology / configuration | Both embedding families and embedding/curator hosts use `ManagedEmbeddingSettings`; profile, internal, constructor and owned-startup checks cover the class. CLI/live-smoke assemble the same validated settings. `editor_service._registry_factory_from_settings` registers `EditorProcessAdapter` per slot; `sam3_service_from_settings` creates `Sam3ProcessAdapter` per slot. Their configured multi-worker routes isolate Torch processes, so no new restriction there. Generic injected library factories do not confer ownership. |
| Failure paths, lifecycle, nesting | Poison regression verifies empty leases/users and refusal of both subsequent admission paths. No changes to scopes, restores, nesting or cleanup algorithm. Fixed registry double unloads and receives the real work-item shape. Existing accepted-chain failure-path residuals remain accepted, not re-proved. |
| Evidence / closed allowlists / stale hashes | Added roots are validated by the existing closed owner schema; evidence comes from verified initialization. Shared `resources.py` remains in leaf and enclosing scopes. No historical hash or evidence rebinding. |
| Harness / tests | Fixed all five Opus defects; additionally create the runs parent and adapt registry work items/unload. Fresh subprocesses assert origin and enable faulthandler; no autouse baseline fixture applies. Named guard doubles supply no cuDNN selector state. No crash, access violation or hang occurred. |
| Platform, security and docs | Reference child retains its existing Windows-only contract; its tracked test skips on other platforms. No network, GPU, model load, dependency install or credential inspection. README overlap wording, N065 inventory/index and prevention note updated. |

### Checks and truthful development outcomes

All commands use canonical Python, `-B -s -X faulthandler`, disabled user site/bytecode, removed `ANTHROPIC_BASE_URL` by name, worktree/copy forward-slash `PYTHONPATH` and `pytest -o pythonpath`, task-owned TEMP/TMP/basetemp/cache/Hypothesis paths, one test command at a time, `-n 0` (Codex exception). Canonical Python 3.12.10, Torch 2.14.0+cu130, pip 25.0.1; initial import origin assertion passed after correcting a PowerShell `-c` quoting failure (no import/test ran in that failed command).

| Check | Actual result / report |
|---|---|
| Follow-up + affected SAM parity unit module | `pytest tests/unit/test_r3_precision_a2_followup.py tests/unit/test_sam3_parity.py -n 0 ...`: **22 passed**; [log](../.tmp/prec-a2-followup/final-tests.txt). Subsequent platform-only skip branch is static on this Windows run and included in copied mutant checks. |
| Initial follow-up development | Six cached failures: SAM fixture helper rejected a nonexistent keyword; profile device overrides invalidated the GPU-sharing topology. Fixed via validated SAM model and valid CUDA identifier overrides (no device access). Only those six reran: **6 passed / 11 deselected**; [log](../.tmp/prec-a2-followup/followup-corrected.txt). Initial streaming diagnostic output was not retained; do not claim its missing summary as acceptance. Final 22-test run supplies complete acceptance output. |
| Eight deferred native nodes | Copied tree; only missing-worktree-venv location guard doubled: child `sys.prefix=<copy>/.venv`; `sam3_process.project_python` and `editor_process.project_editor_python` return canonical executable; test-side skip disabled. Source/path/protocol/config/ownership guards remain real. Initial **2 passed / 6 failed** (missing runs parent; guard patched at an unused binding): [failure log](../.tmp/prec-a2-followup/native-harness.txt). After fixes, only those six reran: **6 passed / 103 deselected**: [log](../.tmp/prec-a2-followup/native-corrected.txt). Thus every one of the eight has a passing result; unchanged SAM passes were not replayed. Model callbacks are stopping doubles, not live inference. |
| Ruff | `ruff check` on all 11 changed Python files: **All checks passed!** Initial import fix and one Error-suffix finding corrected; [final log](../.tmp/prec-a2-followup/ruff-final.txt). |
| Ruff format | Exact `ruff format --check` output: **`11 files already formatted`**. After adding the platform-only test branch, that file's final check output: **`1 file already formatted`**. [logs](../.tmp/prec-a2-followup/format-final.txt), [last-file checks](../.tmp/prec-a2-followup/last-file-checks.txt). |
| Mypy | All seven changed runtime source files: **Success: no issues found in 7 source files**; configured strict target is `src/image_correction`; [log](../.tmp/prec-a2-followup/mypy.txt). |
| Diff/cleanup | Scoped `git diff --check`, LF check and owned-only cleanup recorded below; no Git writes or detached work. |

Full pytest environment/options and absolute mutant command arrays: [commands/results](../.tmp/prec-a2-followup/mutants.json). Native selector: `-k 'real_entrypoint and (sam3_worker or editor_worker or editor_smoke or flux2_smoke)'`, then `--lf` for changed failures only. Shared options: `-o pythonpath=<absolute forward-slash source> -o cache_dir=<task>/cache --basetemp=<task>/pytest`; each copy has its own source and temp paths.

### Targeted mutants

Each mutant ran serially in its own copied source tree, with origin asserted first and faulthandler enabled. No in-place mutation. Five targeted mutations cover changed lines and the explicitly requested R4 guard; **all killed**, no survivors/errors.

| ID | Target | Focused regression / result |
|---|---|---|
| M1 | Remove SAM parity startup | Both fresh policy cases fail unowned; killed. |
| M2 | Remove FLUX reference child startup | Both fresh policy cases fail unowned; killed. |
| M3 | Disable cross-field overlap refusal | Hypothesis finds true/multiple workers; killed. |
| M4 | Remove embedding owned-startup topology defence | Bypassed topology reaches forbidden initializer; killed. |
| MB | Remove `or _TF32_POISONED` in ownership getter | Next poisoned scope admits and fails regression; killed. |

Per-mutant failure logs: `.tmp/prec-a2-followup/{M1,M2,M3,M4,MB}.txt`; full command arrays and exit/verdict in `mutants.json` above. The healthy final tests prove both next-scope and next-startup refusal.

### Stale scopes / not_run

- **Stale:** changed `resources.py` invalidates precision-bound editor/SAM/embedding and enclosing qualification scopes; SDXL/FLUX leaf hashes explicitly include it, Qwen qualification lists it, and embedding smoke lists it plus `managed_embeddings.py`. Public config and embedding/curator startup bytes also changed. SAM parity and reference-probe evidence must be rerun against the new startup implementation. No evidence rehashed, rebound or promoted.
- **not_run:** eight native nodes unguarded—canonical source/.venv roots differ in this worktree; PM must run after integration. The old “only environment blocked” deferral is superseded by repaired harness proof above.
- **not_run:** Linux native/reference child qualification—unavailable here; reference child remains an existing Windows-only probe. Source-level skip is explicit.
- **not_run:** GPU/cuBLAS/cuBLASLt/SDPA under true, numerical/quality/throughput tests, model/provider/network/live-service work—unauthorized/unavailable. N065 GPU gate remains a requirement, not a claim.
- **not_run:** full suite/CI and unchanged accepted-chain tests/probes/mutants—outside this bounded delta; previous review results are not new evidence. No additional mutants needed beyond the five changed-path/R4 targets.
- **not_run:** strict mypy on test doubles/fixtures—the project's configured target is runtime source; their syntax/execution and lint/format are checked.
- Opus non-blocking N1–N4 remain PM-accepted fail-closed residuals; no expansion or re-proof in this follow-up.

### Cleanup and PM file list

Owned scratch cleanup reclaimed **264,111,704 bytes**; retained only approximately 87 KB of cited logs/JSON reports. No links or junctions were traversed; all owned tool sessions completed and subprocesses were waited/reaped. No detached process, server or worker remains. All 11 changed Python files have LF endings. [Final source hashes](../.tmp/prec-a2-followup/manifest.json), [cleanup record](../.tmp/prec-a2-followup/cleanup.json). Scoped diff whitespace check passed. Source copies, mutants, fixture projects, pytest basetemps, redirected temps, Hypothesis/tool caches and driver scripts were deleted.

- Runtime: `src/image_correction/{resources,config,managed_embeddings,embedding_server,knowledge_server,sam3_parity,flux2_reference_smoke}.py`.
- Tests: `tests/fixtures/precision_entrypoint_probe.py`, `tests/fixtures/precision_followup_probe.py`, `tests/unit/test_r3_precision_a2_fix1.py`, `tests/unit/test_r3_precision_a2_followup.py`.
- Documentation/handoff: `configs/README.md`, `docs/note/N065-explicit-model-precision.md`, `docs/note/README.md`, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`, `tasks/R3_PREC_A2_TASK.md`.

Total: 17 intended files (15 modified, two new tests/fixtures). PM-owned planning/status files unchanged. No commit or Git metadata write.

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
10. **Test concurrency (decision 197):** run every pytest, mutant or probe test command through the machine-wide slot limiter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/pm-scripts/test_slot.py -- <absolute interpreter path> -m pytest ...` (absolute paths only). It allows at most 4 test commands at once (2 while a GPU job runs); never bypass it or run test commands in parallel outside it. Exception: a Codex sandbox cannot write the shared lock directory, so Codex agents run tests directly (one test command at a time, -n at most 2) and the PM enforces the limit by scheduling at most 4 test-running agents (2 during GPU jobs).

One-line form for Gemini prompts (agy accepts one line without double quotes):

Rules: work and read only inside your workspace; no subagents, file explorers, web, URL or network tools, read the exact files the task names and finish in this one session; never read or mention any .secrets path; run no commands unless the task says so; do not assume - cite the file or primary source for every claim and label anything unverified as an assumption; if the task is ambiguous, write the question instead of guessing; report truthfully and list what you could not check; leave nothing running.
