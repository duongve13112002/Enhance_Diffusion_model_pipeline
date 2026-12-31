> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PREC attempt 1: independent high-risk review (Claude Opus 5.5)

Agent review under user delegation (decision 176c, second reviewer; the Sol review ran
separately and was not consulted). Candidate: commit 3312090 against 4d3bee1, worktree
`.tmp/worktrees/r3-prec`, branch r3-prec-20261008. Read-only except this file.

## Verdict: FAIL

Two P2 findings with a named wrong result (F1 configuration, F2 evidence binding). Both are
small, local fixes; the rest of the candidate holds up under probing (see coverage).

## Findings

### F1 (P2, reproduced): `knowledge.embedding.allow_tf32: true` breaks every A3 auto-bundle path

- **Bug class:** a new identity field is not passed to every constructor of an expected
  identity; a default parameter (`allow_tf32: bool = False`) hides the omission.
- **Location:** `src/image_correction/knowledge_production.py:1764-1771`
  (`_require_embedding_identity` builds `expected` with `qwen3_prompt_identity(...)` without
  `allow_tf32`). Root cause: `src/image_correction/embedding_families.py:348,372,399`
  default `allow_tf32=False` on `EmbeddingPromptIdentity` and both identity factories.
- **Steps:** probe `.tmp/review-prec-opus/probe_knowledge_tf32.py` (deleted after the run;
  content summarized here). It builds a `ConcreteKnowledgeProductionService` whose managed
  embedding settings have `allow_tf32=True` and whose embedding double's `service_info()`
  returns the identity the real server builds (`embedding_server.qwen3_embedding_identity`
  passes `allow_tf32=settings.allow_tf32`). Then it awaits `_require_embedding_identity()`.
  Interpreter: canonical `.venv`, `-B -s`, `PYTHONPATH=<wt>/src`, import origin asserted.
- **Observed:** `allow_tf32=False`: accepted. `allow_tf32=True`:
  `KnowledgeApiError 409 embedding_identity_mismatch "Embedding identity disagrees with settings."`
- **Expected:** accepted, with identity.allow_tf32 True.
- **Wrong outcome:** `_require_embedding_identity` runs on auto-bundle freeze
  (`knowledge_production.py:1340,1349`) and on index builds when auto-bundle is enabled
  (`:1936,1939,2087,2101`). Setting the user-selectable managed embedding TF32 value to
  `true` therefore makes every A3 index build and auto-bundle freeze fail with 409. The
  setting decision 179 requires cannot be used. The audit row "Managed embedding TF32 ...
  assembler passes value" is incomplete, and no test covers a true value end to end.
- **Minimal fix:** pass `allow_tf32=managed.allow_tf32` at `:1765`. Remove the `= False`
  defaults from `EmbeddingPromptIdentity.allow_tf32`, `qwen3_prompt_identity` and
  `embeddinggemma2_prompt_identity` so a missing argument fails statically and at runtime.
  Add a regression test that drives `_require_embedding_identity` (or an auto-bundle freeze)
  with `allow_tf32=True`.
- **Sibling sweep:** every `qwen3_prompt_identity` / `embeddinggemma2_prompt_identity`
  call in `src/`: `embedding_server.py:691,714` and `knowledge_production.py:222` pass the
  flag; only `:1765` omits it. `scripts/` has no caller. The runtime dataclasses
  `SdxlBackendConfig` (`local_editor.py:210-215`), `Flux2BackendConfig.allow_tf32` and
  `Qwen21BackendConfig.allow_tf32` keep source defaults. Every current assembly site passes
  them explicitly (`editor_service.py:1002,1140,1168-1176`, `editor_smoke.py:807-813`,
  `flux2_smoke.py:856`, `sam3_adapter.py:555`), but the same default-masks-omission hazard
  remains (see note N3).

### F2 (P2, reproduced): SDXL `weights_variant: none` records `weights_cast: false` for reduced-precision compute

- **Bug class:** evidence derived from a hard-coded assumption, not from the selected
  artifact's stored dtype.
- **Location:** `src/image_correction/local_editor.py:609-610`:
  `"weights_cast": self.config.weights_variant == "fp16" and self.config.dtype != "float16"`.
- **Steps:** probe `.tmp/review-prec-opus/probe_sdxl_cast.py` (deleted). It calls
  `SdxlDiffusersBackend._result()` on a synthetic PNG for each (variant, dtype) pair, using
  the tracked `backend_config` / `make_request` test helpers. No pipeline, model or GPU
  call.
- **Observed:** `none` + `float16` gives `weights_cast=False`; `none` + `bfloat16` gives
  `weights_cast=False`. The other four combinations are correct.
- **Expected:** `True` in both cases. The non-variant files at the pinned revision are the
  full-precision weights. The removed `_validate_manifest` branch called them "duplicate
  full-precision weights", and the task file says selecting `none` means
  "full-precision hashes". Loading them with `torch_dtype=float16/bfloat16` casts F32 to
  reduced precision.
- **Wrong outcome:** once a `none` manifest is pinned (the brief says this is supported),
  each such candidate's `RawCandidateProvenance.execution_precision`, and the managed
  Images Edit `x_torch_execution_precision` body, states that no weight cast happened when
  one did. Evidence binding is in the high-risk class. Reachability today is limited
  because no tracked `none` manifest exists. The PM may downgrade the severity on that
  ground, but the defect is in implemented, config-selectable behaviour.
- **Minimal fix:** derive the cast from the stored dtype bound to the variant
  (`{"fp16": "float16", "none": "float32"}[weights_variant] != dtype`). Better, read the
  stored dtype from the manifest or the safetensors header. Extend
  `test_sdxl_candidate_records_observed_flags_and_cast` to all six (variant, dtype) pairs.
- **Sibling sweep:** FLUX (`flux2_editor.py:600-611`) and Qwen (`qwen21_editor.py:852-863`)
  use `weights_cast = dtype == "float32"`. That is consistent with their BF16 safetensors
  packages and with GGUF dequantization being recorded as `weight_quantization`, not as a
  cast. Their `weight_quantization` strings are artifact-bound to pinned file names
  (`config.py:192,228,2406`). Embedding backends record `compute_dtype` plus TF32 only and
  make no stored-weight claim. No other instance found.

### F3 (P3, reproduced by mutant; non-blocking): SDXL load-time variant and manifest verification is untested

- **Bug class:** a safety control exists only in untested code (test adequacy).
- **Location:** `src/image_correction/local_editor.py:468-478` (the
  `verify_sdxl_inpaint_snapshot` call inside `SdxlDiffusersBackend._load`).
- **Steps:** reviewer mutant R3 on a copied source tree, import origin asserted, replaced the
  call with a no-op. Ran `test_r3_precision.py`, `test_r3_precision_attacks.py` and
  `test_local_editor.py`, deselecting the child-process test because it asserts the
  worktree import origin.
- **Observed:** 100 passed; the mutant survives. **Expected:** at least one test where
  `_load` with a mismatched `weights_variant`, digest or disk closure raises before the
  pipeline loader is called.
- **Why it matters:** the owned editor worker (`editor_worker.py:214`) builds
  `SdxlBackendConfig` from the launch payload. There, `_load` is the only variant check
  before Diffusers reads weights; service-start verification runs in the parent. A future
  regression would go unnoticed. No wrong result today, so P3.
- **Minimal fix:** add a test that calls `SdxlDiffusersBackend.load()` with a
  `fixture_snapshot(..., "fp16")` and a config of `weights_variant="none"` (and a wrong
  digest), and asserts `LocalEditorError` and that the loader double was never called.

## Coverage table

| Dimension | Checked how | Result |
|---|---|---|
| Research evidence table | Read task file; checked TF32 and WeeLLM claims against installed source | Present. TF32 claim confirmed (below). WeeLLM `_resolve_dtype` (weebasepipeline.py:350,568-595) substitutes F32 for unsupported BF16, and the adapter now refuses that before loading |
| (1) SDXL variant bound to manifest and disk | Read `editor_artifacts.py`, `model_artifacts.py`, `local_editor._load`; probe recomputed the tracked manifest digest; mutant R2 | Variant must equal manifest metadata; digest covers canonical content including `weights_variant`; exact-case `.safetensors` closure checked with string compare (WindowsPath compare in `_verify_directory` is case-insensitive, so this check is the only case guard); verified again on every `_load`; no fallback. The loader gets `variant=None` or `"fp16"` from config only |
| (2) Allowlists vs primary sources | Read config validators, `editor_compute_bytes`, `exact_weellm_dtype`; installed WeeLLM source | FLUX and Qwen accept BF16 and F32; FP16 refused at config and at backend-config level; WeeLLM hardware substitution refused; SDXL keeps F16, BF16 and F32 (unchanged), CPU F32 only. No primary-source mismatch found |
| (3) TF32 apply, readback, restore | Fresh-interpreter probe with installed torch 2.14.0+cu130 (CPU only); read `torch_tf32_scope` and every call site | Defaults: matmul False, cuDNN True. Setter and readback agree. `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE=1` only changes the baseline (matmul True); an explicit False reads back False, so the scope applies and restores correctly. A mixed legacy and new `fp32_precision` API makes the cuDNN getter raise, so the scope refuses (fail-closed). `NVIDIA_TF32_OVERRIDE` is neither observed nor recorded (note N1). Every load and compute path in SAM, SDXL, FLUX, Qwen and both embedding backends is wrapped; conflicting policies refuse; state is restored on every exit |
| (4) Configuration audit | Read the audit rows; probe dropped `allow_tf32` from each example profile | Editor and embedding sections require an explicit value; SAM silently accepts omission and uses False (note N2). F1 is the missing-propagation gap. The other rows have tests |
| (5) Evidence binding and pins | Probe: the tracked manifest digest equals the new constant `df80...`; without `weights_variant` it equals the old `ff66...` | The pin change is exactly the metadata key; no weight hash, size or revision changed; `test_evidence_hash_scopes.py` is untouched and passes. Stale scopes and marker re-adoption are disclosed honestly. F2 is an evidence defect |
| (6) Sibling sweep, src precision literals | Grep for `variant=`, `torch_dtype=`, `dtype=torch.`, `.half()`, `"bfloat16"`, `"float16"`, `allow_tf32` | No remaining hardcoded variant. The only casts are F32 output normalization in the embedding backends (safety-bound). Leftover default-valued precision parameters are listed in notes N3 and N4 |
| Lifecycle and cleanup | Read SDXL, FLUX and Qwen load paths | The scope wraps placement; the failure paths (`unload`, `pipeline.to("cpu")`) are unchanged |
| Concurrency | Read the scope lock and refcount; tracked concurrency test passed | Same-policy overlap is allowed; a conflicting policy refuses; this is process-global by design |
| Security and secrets | Diff inspection | No secret paths, network or credential changes |
| Tests and mutants | Touched-file run plus 3 reviewer mutants on a copied tree | See below |
| Docs | N065, configs README, implementation-notes | Consistent with the code apart from F1 and F2; small doc nit N5 |

## Commands and results

All runs used the canonical interpreter `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`
with `-B -s`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<wt>/src`,
`-o pythonpath=<wt>/src`, TEMP, TMP and basetemp under `<wt>/.tmp/review-prec-opus/`,
and at most 2 workers.

| Check | Class | Result |
|---|---|---|
| Touched tests (18 changed test files, `test_evidence_hash_scopes.py` and `test_knowledge_digest_v2.py` for the identity delta), `-n 2` | unit / mock_contract | 896 passed, 6 skipped (absent pinned tokenizer and processor files; no symlink privilege), 171.9 s |
| `test_r3_precision.py::test_managed_sdxl_precision_keys_must_be_explicit` | unit | 4 passed |
| Probes: TF32 torch semantics (fresh interpreters, override environment), knowledge identity (F1), SDXL cast (F2), manifest pin, allow_tf32 omission, two Windows case-rename verifier probes | CPU probe | as reported above; probe scripts deleted with the scratch |
| Mutants on a copied source tree (import origin asserted) | mutation | R1 (admit a conflicting TF32 policy, `resources.py`): killed by `test_tf32_concurrent_same_policy_overlaps_conflicting_policy_refuses`. R2 (drop the SDXL closure/casing raise, `editor_artifacts.py:104`): killed by `test_sdxl_variant_never_falls_back[case]`. A probe confirmed that the base `_verify_directory` accepts a case-renamed file on Windows, so this check is the only guard. My first R2 form was invalid because of operator precedence and was rerun. R3 (no-op the `_load` verification): SURVIVED, see F3. The first R3 run was "killed" only by the origin-asserting child test; that result is discarded |
| Ruff, mypy | static | not_run (PM: clean; no concrete suspicion) |
| GPU, model load, NVIDIA_TF32_OVERRIDE live effect, VAE numerics | GPU live | not_run (prohibited) |

## Non-blocking notes (not findings)

- N1: `NVIDIA_TF32_OVERRIDE=0` disables TF32 inside cuBLAS and cuDNN regardless of the
  framework flags. The evidence keys hold framework flags only, so a run with
  `allow_tf32: true` under that environment records `true` while the math is IEEE.
  Consider recording the environment value with the TF32 evidence, or documenting in N065
  that the keys are framework flags, not kernel behaviour.
- N2: `SegmentationSettings.allow_tf32` omission silently becomes False, while the editor
  and embedding sections refuse omission. This matches SAM's existing default pattern
  (`dtype` defaults to bf16), but it is asymmetric with the decision 179 wording "never
  hidden".
- N3: Source defaults remain where omission would silently bind a value:
  `SdxlBackendConfig` (`weights_variant="fp16"`, manifest path and digest,
  `allow_tf32=False`), `Flux2BackendConfig.allow_tf32` and `Qwen21BackendConfig.allow_tf32`;
  `editor_safetensors.safetensors_descriptor` and `preflight_safetensors_package`
  `dtype="bfloat16"`; `editor_smoke._verify_configured_snapshot` `getattr(..., "fp16")`
  fallbacks. All current callers pass explicit values, but F1 shows how this pattern
  fails.
- N4: SDXL `artifact_manifest_path` is no longer pinned to the tracked manifest for the
  `fp16` variant. An operator-pinned manifest with the same repository, revision and file
  names but different file hashes is accepted, while `SdxlQualificationReport` still
  states the pinned `model_revision`. The report does record the differing
  `artifact_manifest_sha256`, so nothing is hidden. Consider requiring the approved digest
  when `weights_variant == "fp16"`.
- N5: `verify_sdxl_inpaint_snapshot` now runs a full SHA-256 rehash of the snapshot
  (`_verify_directory`) on every on-demand `_load` as well as at service start. That adds
  load latency per queue drain, unmeasured. The `knowledge_auto_bundles.threshold_set_digest`
  docstring still says "all ten" identity fields; there are now eleven.
- N6: `weights_variant: none` cannot currently be adopted: `bootstrap_sdxl_inpaint_snapshot`
  only uses the approved fp16 manifest, so no tool writes a matching marker. This is
  disclosed as a setup need; it should be named explicitly in N065.
- N7: Ignored live profiles (`configs/evaluation/*.local.yaml`) for SDXL and editors will
  fail validation until they declare `weights_variant`, `artifact_manifest_sha256` and
  `allow_tf32`. This is a PM integration step.

## Handoff

- **Current status:** REVIEWING. Second high-risk review: FAIL on F1 and F2 (P2).
- **What was already done:** Full single-pass review of the riskiest code (TF32 scope,
  SDXL artifact binding, FLUX and Qwen allowlists and admission, embedding identity),
  touched tests, 7 probes, 3 mutants. Scratch deleted.
- **What the next agent must do:** Fix F1 (pass the flag at `knowledge_production.py:1765`,
  remove the identity defaults, add a true-value test) and F2 (stored-dtype-based
  `weights_cast` with a 6-case test) in one attempt. F3's test can ride along. Triage
  notes N1-N7.
- **What must not be repeated:** Do not rerun the full touched selection for a re-review;
  rerun only the F1 and F2 tests plus `test_r3_precision.py`. The manifest pin and the
  hash-scope check are verified for these bytes.
