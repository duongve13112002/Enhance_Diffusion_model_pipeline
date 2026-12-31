> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PREC attempt 2 fix round 1: delta re-review (Claude Opus 5.5)

- **Reviewer:** Claude Opus 5.5, high effort, fresh session. This is an agent review under user delegation, not a human review. I did not write this change. I own the runtime probes; a Gemini reviewer checks the same delta statically.
- **Scope:** `git diff f1e2cd2 41fe018` (46 files) on branch `r3-prec-20261008`, HEAD `41fe018`. The worktree was clean before and after the review.
- **Inputs:** the merged list (`.tmp/codex-prompts/r3-prec-a2-fix1-sol.md`), both first reviews, and the fix-round section of `tasks/R3_PREC_A2_TASK.md`.
- **Environment:**
  - Canonical `.venv` Python 3.12.10, Torch 2.14.0+cu130, CPU only.
  - Interpreter flags `-B -s -X faulthandler`; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<wt>/src`. `ANTHROPIC_BASE_URL` was removed for every test process.
  - The `image_correction` import origin was asserted in every probe and mutant tree.
  - Every test, probe and mutant command went through `test_slot.py`.
  - No GPU, model, download or network was used, and `.secrets/` was never touched.

## Verdict: FAIL

The delta closes F2, S1, S2, S3, F3 and F4. F1 is PARTIAL. Three P2 findings have named wrong outcomes:

- **R1:** two project-owned compute entrypoints were missed, so the F1 class is still open.
- **R2:** the eight deferred production-shaped native-entrypoint tests are broken, not just blocked by the environment.
- **R3:** `allow_tf32: true` combined with an in-process `worker_count > 1` is admitted, then fails concurrent requests at runtime.

There is also one new P3 (R4: a surviving mutant) and one P3 documentation residual (R5).

## Decisive production-shaped check

All rows below ran in fresh processes from pristine Torch (cuDNN conv and rnn read `tf32`, the legacy mode reads `highest`), with no test-supplied cuDNN state.

| Entrypoint | `false` | `true` | Evidence |
|---|---|---|---|
| `embedding_server`, `knowledge_server`, `cli`, `embedding_live_smoke`, `editor_server`, `editor_qualification`, `flux2_qualification`, `qwen21_qualification` (base, service and HTTP variants) | admitted | admitted | Tracked `test_real_entrypoint_owned_startup_without_test_baseline` and `test_real_qualification_variants_*`: 100 passed, 9 skipped in the module run |
| Second policy in the same host (embedding, knowledge, cli) | refused before the model callback (`unsupported_precision_baseline`) | refused | Tracked `test_real_host_refuses_second_policy_before_model_callback` |
| Mixed policy tuple | refused before Torch is imported | n/a | Tracked `test_mixed_policies_preflight_before_import` |
| `sam3_worker.main` (real worker; only the venv-location guard is doubled) | admitted, ok | admitted, ok | Reviewer `native_wrap.py` (labelled guard double plus harness fix) |
| `editor_worker.main` (real worker; only the guard is doubled) | owned startup (`entrypoint: editor_worker`), load under the real scope, `ready` frame, correct five-key evidence | same, with `tf32` evidence | Reviewer `editor_worker_probe.py`. The run then stops in the registry double after `ready`, which is unrelated to precision. |
| `editor_smoke`, `flux2_smoke` children | reasoned: startup at `editor_smoke.py:984-986` and `flux2_smoke.py:1117-1119` runs before the backend and model | reasoned | The tracked tests cannot run (R2) |
| `sam3_parity.main`, `flux2_reference_smoke --child` | **refused** (no owned startup) | **refused** | R1 |
| Unowned library use (bare scope; the Qwen embedding route; SAM loader and batch; FLUX compute) | refused with `unsupported_precision_baseline` | refused, same code | Reviewer probes |

**Is the true-policy overlap refusal a wrong result or a correct fail-closed refusal?** It is correct and fail-closed as a primitive, and it is a concrete wrong result in one admitted topology.

- **Why the primitive is correct:** inside a true scope begun from a `highest` baseline, the legacy getter raises. Overlap therefore cannot verify that the baseline is unchanged. The refusal happens before the lease is counted, nothing is published, and the next scope works.
- **Where `true` stays fully usable:** every process that runs one scope at a time. That covers every committed profile (`worker_count: 1` everywhere), the SAM and editor workers, and the transient FLUX and Qwen children. Each of them passed `true` above.
- **Where it breaks:** the in-process managed embedding service with `worker_count >= 2`. That configuration passes validation and owned startup, but overlapping requests fail at runtime (R3).

## Per-finding status

| ID | Status | Evidence |
|---|---|---|
| F1 (P1) | **PARTIAL** | <ul><li>Production routes are fixed. The original F1 routes now pass when owned: the Qwen embedding route passed, and the SAM loader and batch passed. Unowned, they refuse with the precise code instead of generic "could not be loaded" or "inference failed" errors.</li><li>Not closed: R1 (two missed entrypoints) and R2 (required tests).</li></ul> |
| F2 (P2) | **FIXED** | <ul><li>Probe `f2_preset`: per-op new-API presets `ieee/ieee` and `tf32/ieee` (false), and `ieee/tf32` (true), are admitted after owned startup and the scope succeeds.</li><li>The snapshot uses only op-qualified getters.</li><li>`git grep` finds no aggregate `cudnn.allow_tf32` in `src`.</li></ul> |
| S1 (P2) | **FIXED** | Probe `s1`: <ul><li>A whole-policy swap is refused for both policies ("evidence differs").</li><li>A single-field flip is refused.</li><li>A real `logging.Handler` that mutates `record.tf32` and `precision_owner` has no effect, for both policies.</li><li>State is restored and the next scope works.</li></ul> |
| S2 (P2) | **FIXED** (see note N1) | <ul><li>Sol's case (true, `highest` baseline, same-policy legacy setter) is now refused and the process is poisoned. Before the fix it published success with `high`.</li><li>A `medium` baseline is refused for both policies.</li><li>An opposite-policy legacy setter inside a true scope is refused at exit.</li><li>The legacy state cannot be restored without the broad setter; the poisoned process refuses further work, which is fail-closed.</li></ul> |
| S3 (P2) | **FIXED** | <ul><li>The author's 16 boundaries pass.</li><li>11 additional reviewer boundaries all unwind: users 0, leases empty, baseline `None`, not poisoned, exact snapshot, next scope ok. They cover the logging line, the pre-yield evidence check, admission readback, `_active_precision`, exit `validate_tf32_evidence`, and these `_finish_precision_lease` points: `if last or unpublished`, the second `_TF32_BASELINE = None`, and `last =`.</li><li>An interrupted owned startup (at the `rnn` write and at `_TF32_OWNER =`) poisons the process and refuses with the precise code.</li></ul> |
| F3 (P3) | **FIXED** | <ul><li>The author's M3, M4 and M5 tests are present: a non-last drift raises, a joiner refuses via an `entered` flag, and the CUDA/all and CPU parents are refused.</li><li>Reviewer mutants MA and MC were killed (below).</li><li>A new, separate gap is R4.</li></ul> |
| F4 (P3) | **FIXED**, with residual R5 | `configs/README.md` and N065 now describe the owned cuDNN baseline and CUDA-only restoration. N065 records the N1 GPU gate for `true` as a requirement, not a claim. |

### Sol F1 acceptance conditions

1. **Fix F2 first; the aggregate getter is not the authority: MET.**
2. **Enumerate each owned entrypoint and preflight before model load: PARTIAL.**
   - Two entrypoints are missing (R1).
   - No process hosts two routes with different policies. The helper refuses a mixed tuple before importing Torch, and refuses a second policy before the model callback.
3. **The marker comes from verified startup, is bound to the Torch object, process and policy, and is part of the closed schema and hash scopes: MET.**
   - `TorchExecutionPrecision` and `SamResponse` validate a closed marker.
   - A managed environment observation without a marker is refused.
   - Leaf hashes include `resources.py` and `editor_contracts.py`.
   - Embedding results carry the marker in an open dict with no consumer (note N3).
4. **One policy per process as validated configuration behaviour: MET at runtime preflight; no new field is needed.** R3 is the configuration gap next to it.
5. **No initialization in library scopes, no DEFAULT restoration, no broad matmul setter: MET.**
   - The scope never writes cuDNN.
   - Startup writes only the `conv` and `rnn` op selectors.
   - `src` contains no `set_float32_matmul_precision` and no `matmul.allow_tf32 =` setter.

## New findings

### R1 (P2): two project-owned in-process compute entrypoints never establish ownership, so every policy is refused (F1 class still open)

- **Bug class:** an incomplete entrypoint inventory, the same class as F1.
- **Root cause:** the startup inventory covers worker, server and qualification roots, but it misses two `__main__` roots that construct Torch backends in their own process.
- **Locations:**
  - `src/image_correction/sam3_parity.py:89`: the default `adapter_factory=Sam3Adapter`.
  - `sam3_parity.py:133-135`: both modes load and run in-process.
  - `sam3_parity.py:460-472`: `main`, which never initializes ownership.
  - `src/image_correction/flux2_reference_smoke.py:150-152`: the `--child` path runs `Flux2KleinNativeMaskBackend(config).infer_raw_batch(...)`.
  - A grep finds no `initialize_owned`/`precision` reference in either file.
- **Reproduction:**
  1. Probe `route_sam false unowned <tmp>` runs the real `Sam3Adapter` loader and batch functions from `tests.unit.test_sam3_adapter`, imported directly so no autouse fixture applies.
     - Observed: `Sam3AdapterError code=unsupported_precision_baseline` for both the loader and the batch.
     - Control: `route_sam false owned` passes both.
  2. Probe `flux_backend_unowned {false,true} <tmp>` runs the real `Flux2KleinNativeMaskBackend.infer_raw_batch`. Only the pipeline is doubled, plus a labelled CPU generator device.
     - Observed: `LocalEditorError code=unsupported_precision_baseline` for both policies.
     - Control: the same probe after `initialize_owned_torch_precision((policy,), "flux2_smoke")` returns 1 image for both policies.
- **Code path (reasoned):**
  - `sam3_parity.main` → `run_sam3_parity` → `_run_mode` → `Sam3Adapter.process_batch` → loader `require_owned_torch_precision` → `Sam3AdapterError`. The result is evidence `passed: false` and exit 2.
  - The reference child → `infer_raw_batch` → `_load_pinned_weellm_pipeline:856` `require_owned_torch_precision` → `LocalEditorError`. The result is a `child-*-failure.json` with `error_code: unsupported_precision_baseline` and exit 1.
- **Expected:** these documented live GPU qualification commands (SAM cached-versus-uncached parity, FLUX multi-reference probe) run under the configured policy.
- **Observed:** they are refused under every policy.
  - For `true` this is a regression from d937a46, which admitted pristine `true`.
  - N065's entry-root list repeats the omission.
- **Sibling sweep:** I checked every `__main__` and `--child` root and every in-process constructor of `Sam3Adapter`, `SdxlDiffusersBackend`, `Flux2KleinNativeMaskBackend`, `Qwen21ReferenceEditBackend` and the embedding factories.
  - `qwen_condition_diagnostic`, `images_edit_*`, `b3_cluster_smoke`, `flux2_private_http` and `gemini_*` delegate to workers or HTTP.
  - `editor_process` admission objects run no scope.
  - Only these two are missed.
- **Minimal fix:**
  - Add `sam3_parity` and `flux2_reference_smoke` to `PRECISION_ENTRYPOINTS`.
  - Initialize from the validated policy before any adapter or backend construction: `segmentation.allow_tf32` in `run_sam3_parity` or `main`, and the backend `allow_tf32` in the reference child after the config is parsed.
  - Add fresh false/true entrypoint tests.

### R2 (P2): the eight deferred production-shaped native-entrypoint tests cannot pass anywhere, so F1's required evidence is missing and the handoff's not_run reason is incorrect

- **Bug class:** a success-shaped deferral. The tests exist but fail for reasons other than the stated blocker.
- **Location:** the `tests/fixtures/precision_entrypoint_probe.py` branches behind `test_real_entrypoint_owned_startup_without_test_baseline[{sam3_worker,editor_worker,editor_smoke,flux2_smoke}-{False,True}]` (`tests/unit/test_r3_precision_a2_fix1.py:96-103`).
- **What the handoff says:** "Canonical venv and source must share the integrated root."
- **What actually breaks:** independent of that blocker, the branches have these defects.

| Defect | Location | Failure | Affected branches |
|---|---|---|---|
| (a) `tests` package not importable | `:129`, `:185` | `fresh()` runs the fixture as a script, so `sys.path[0]` is `tests/fixtures`. `ROOT` is never on the path; only `tests/unit` is inserted at `:26`. Result: `ModuleNotFoundError: No module named 'tests'`. I confirmed that the canonical venv's only `.pth` path entry is `<root>/src`. | `sam3_worker`, `editor_worker` |
| (b) `SdxlBackendConfig` omits 12 required arguments | `:188`, `:382` | `TypeError` | `editor_worker`, `editor_smoke` |
| (c) RSS budget below the minimum | `:215` | `max_process_rss_bytes: 1000000000` is below the `1 << 30` minimum (`editor_process.py:136`): "editor process RAM budget is invalid" | `editor_worker` |
| (d) Wrong registry patched | `:240` | The fixture patches `editor_service.EditorBackendRegistry`, but the worker uses `local_editor.EditorBackendRegistry`, and the double has no `backend_id`: "editor backend identity is invalid" | `editor_worker` |
| (e) Invalid FLUX config | `:412` | `Flux2BackendConfig` gets non-existent `models/test-owned-*` paths and `device="cpu"`: `ProjectPathError` | `flux2_smoke` |

- **Reproduction:**
  - **`native_wrap.py`:** runs the author's fixture unchanged. The only double is the venv-location guard: `sys.prefix` is presented as `<wt>/.venv`, and `project_python` returns the canonical interpreter. Run through `native_drive.py` over 4 entrypoints and 2 policies, it produced the errors above.
  - **`harness_fix`:** adds only the worktree root to `sys.path`. With it, `sam3_worker` passes both policies, while `editor_worker` still fails with (b).
  - **`editor_worker_probe.py`:** uses the fixture structure with a complete config from `test_local_editor.backend_config`, `1 << 30` RSS, and the correct registry patch. It reaches owned startup, load and `ready` with correct evidence for both policies.
- **Expected:** the brief requires production-shaped fresh-process tests through each real entrypoint for both policies. Deferred tests should pass once the stated blocker is removed.
- **Observed:** on integrated main, all eight would fail. No tracked evidence exists for the two production worker processes or for the two smoke children.
- **Runtime impact:** none found. My substitute probes show the `sam3_worker` and `editor_worker` runtime paths are correct, so the fix is test-only.
- **Minimal fix:**
  - Put `ROOT` on `sys.path` in the fixture, or set it in `fresh()`'s `PYTHONPATH`.
  - Build configs from the existing test helpers.
  - Use valid launch bounds and patch the registry the worker actually uses.
  - Run the eight nodes once with the guard double in the worktree to prove the harness, then rerun them unguarded on integrated main.
  - Correct the not_run reason in the task file.

### R3 (P2, reproduced): `allow_tf32: true` with in-process `worker_count >= 2` is admitted, then fails concurrent requests at runtime

- **Bug class:** a capacity or topology refusal that is discovered at request time instead of at preflight.
- **Root cause:** the new joiner rule (`resources.py:795`, "overlapping legacy state is unobservable") refuses any overlap under `true`. However, `ManagedEmbeddingSettings` admits up to 64 device workers in one process (`managed_embeddings.py:83,120`), and each worker enters its own scope from its own executor thread. No validator or startup check refuses the combination.
- **Reproduction:** probe `service_overlap {false,true} <tmp>`.
  - **Setup:** the real `ManagedEmbeddingService` scheduler with `device_ids ("cpu:0","cpu:1")`, `worker_count 2`, `max_batch_inputs 1` and two concurrent `embed` calls. Owned startup uses the `embedding_server` entrypoint.
  - **Double:** a labelled backend whose `encode` enters the real `torch_tf32_scope` in `asyncio.to_thread`, as `qwen_embedding_backend.encode` does through its executor.
  - **`false`:** both requests return `ok`, and both devices entered the scope.
  - **`true`:** the results are `["ok", "ManagedEmbeddingError:managed_embedding_failed"]` and only `cpu:0` entered.
  - **Resource-level control:** `overlap_threads true` refuses the second thread with `unsupported_precision_baseline`, and `false` admits both.
  - **Loads:** concurrent first-request loads on two slots overlap the same way (reasoned).
- **Expected:** CLAUDE.md section 8 says a backend that cannot overlap must report its real capacity or be refused as unsupported, never fail admitted requests. The combination should be refused at configuration or owned startup with a precise code, or reported as capacity one.
- **Observed:** a validated configuration that advertises N-way capacity fails some valid requests depending on timing. The service also maps the cause to the generic `managed_embedding_failed` or `managed_embedding_backend_unavailable`, so operators cannot see it.
- **Impact on committed profiles:** none. All of them use `worker_count: 1`, and `true` still needs the GPU gate. The limitation sits on the H200 multi-GPU embedding path that section 8 requires.
- **Minimal fix:**
  - Add a cross-field refusal: when `allow_tf32` is true, `worker_count` must be 1 for in-process managed embedding, enforced in the settings validator or in `serve_managed_embedding_service` before composition.
  - Add an override or failure test and a Configuration audit row.
  - Add a `configs/README.md` row.

### R4 (P3, mutant): poisoned-state refusal has no killing test

- **Mutant MB:** remove `or _TF32_POISONED` from `torch_precision_ownership` (`resources.py:457`). It survived the focused files: 156 passed.
- **The behaviour is correct:**
  - Probe `s2 true legacy_same` shows `poisoned: true`, and the next scope is refused with `unsupported_precision_baseline`.
  - The interrupted-startup probes show the same.
- **Why it matters:** the audit row "one policy / process ... poisoned-state refusal" claims a test that does not exist.
- **Fix:** add one regression test: after an exact-restoration failure, the next scope and the next startup are both refused.

### R5 (P3, documentation; the PM can fix it at integration)

- `configs/README.md:366` (a changed line) still says "Concurrent services in one process may overlap under the same TF32 policy". That is false for `true`; N065 states the limit correctly.
- The N065 entry-root list omits the two R1 roots.

## Non-blocking notes

- **N1 (reasoned):** inside a false scope, the legacy setter `torch.backends.cuda.matmul.allow_tf32 = True` is invisible to the active snapshot, because the explicit `ieee` selector masks the legacy field and the getter still reads `highest`.
  - A single user is fail-closed: probe `s2 false legacy_opposite` refuses at restore and poisons the process.
  - A non-last overlapping user's exit cannot see this change.
  - Whether cuBLAS honours the masked legacy field while the selector is explicitly `ieee` cannot be shown on CPU. Add this case to the N1 GPU gate.
- **N2:** a restore failure raises a plain `RuntimeError`, not `TorchPrecisionError`. Editor and SAM error mapping therefore reports `runtime_failed` rather than `unsupported_precision_baseline` for a poisoned process.
- **N3:** embedding `execution_precision.precision_owner` sits in an open `dict[str, object]` with no consumer validation. That container predates this delta; only the marker is new.
- **N4:** `read_tf32` is test-only and still reads the legacy CUDA getter. This is unchanged from the first review's N3.

## Coverage table

| Dimension | How checked | Result |
|---|---|---|
| F1 to F4 and S1 to S3 fixes | The probes above; diff reading of `resources.py`, the entrypoints, contracts and adapters | Statuses above |
| Entrypoint inventory | Grep of every `__main__`/`--child` root and every in-process backend constructor; caller trace | R1 |
| Production-shaped fresh-process startup | 24 tracked entrypoint nodes plus reviewer worker probes, both policies | 16 pass; 8 broken (R2) |
| Concurrency and capacity | Thread overlap; real managed-embedding scheduler with 2 workers | R3 |
| Evidence binding and closed schema | Tracked marker and contract tests; S1 swap and handler probes; leaf-hash tests | Clean (N3) |
| Lifecycle and interruption | 11 reviewer interrupt boundaries; interrupted startup; poison paths | Clean (R4 test gap) |
| Configuration audit | Fix-round rows against profiles and validators; one-policy rule; `worker_count` topology | No new field needed for one policy per process; missing cross-field rule (R3) |
| Security and secrets | Diff scan; no credential paths; `.secrets/` untouched | Clean |
| Stale hash scopes | `test_evidence_hash_scopes.py` rerun; leaf-hash tests | Pass |
| Tests and mutation | Fix-round module plus core precision files rerun; 3 reviewer mutants | R2, R4 |
| Docs | `configs/README.md`, N065 and the index diff | R5 |
| Platform | Windows CPU only | Linux, GPU and kernels `not_run` |

## Tests, probes and mutants run

All commands went through `test_slot.py` (one slot each), using the canonical interpreter with `-B -s -X faulthandler`.

| Check | Result | Class |
|---|---|---|
| `pytest tests/unit/test_r3_precision_a2_fix1.py -n 2 --hypothesis-profile=explore` | 100 passed, 9 skipped (8 native nodes and 1 inapplicable), 80 s | unit, property, fresh-process CPU |
| `pytest tests/unit/test_r3_precision.py test_r3_precision_a2.py test_r3_precision_fix1.py test_evidence_hash_scopes.py -n 2` | 325 passed, 129 s. Rerun because the author's `core-final` run had a failure that was re-verified only in another selection. | unit, fresh-process CPU |
| `drive.py` batches 1 to 4: 55 fresh processes covering unowned, owned, F2, S1, S2, overlap, `service_overlap`, routes, FLUX, and 12 interrupt cases | As reported above. Four batch-1 route runs, three FLUX config runs and one interrupt needle (`if tf32_environment ...` occurrence 1) were reviewer setup errors; they were corrected and rerun, and are not evidence. | CPU selectors; mock_contract (labelled doubles) |
| `native_wrap.py` / `native_drive.py`: 8, then 4 processes | R2 failures; `sam3_worker` ok for both policies with the harness fix | mock_contract (guard double) |
| `editor_worker_probe.py`, both policies | Owned startup, load and `ready` with correct evidence | mock_contract (guard and backend doubles) |
| Mutant MA: non-last user restores (`resources.py:742`) | Killed: 3 failed (`test_r3_precision_a2` nested and concurrent, `fix1` `unobservable_overlap`) | mutation |
| Mutant MB: drop the `_TF32_POISONED` refusal (`:457`) | **Survived**: 156 passed (R4) | mutation |
| Mutant MC: register rollback authority after readback | Killed: 2 failed (`test_evidence_construction_failure_rolls_back_before_admission`) | mutation |

Mutants ran on copied trees (`src`, `tests`, `configs`, `contracts`, `prompts`, `pyproject.toml`) with the origin asserted, using `test_r3_precision_a2_fix1.py` (`-k "not real_"`) plus `test_r3_precision_a2.py`.

## not_run

- **Ruff, format and mypy:** no concrete suspicion; the author's output is recorded.
- **Full suite and CI:** outside the reviewer's scope.
- **Other delta test files** (editors, smokes, safetensors, Qwen, FLUX, managed server): the author ran them on the same bytes, and my probes cover the changed precision paths.
- **Author mutants M1 to M10:** sampled through the tests named in the task file; not replayed.
- **Unguarded native nodes on integrated main:** they require the PM's integration, and R2 must be fixed first.
- **`editor_smoke` and `flux2_smoke` children through their real `_run_child`:** the fixture is broken (R2). Their startup ordering is reasoned from source only.
- **Hardware and live work:** GPU, cuBLAS/cuBLASLt/SDPA under `true` (the N1 gate), Linux, live models, numerics and performance are unavailable or unauthorized.

## Cleanup

My scratch directory `.tmp/rev-claude-fix1/` was deleted after this file was written. It held the probe and driver scripts, three mutant trees, basetemps and caches; no links or junctions were traversed. No source or test files were edited, and nothing was committed. `models/editors/fixture` already existed and is not mine; the probe reused it and created nothing there.
