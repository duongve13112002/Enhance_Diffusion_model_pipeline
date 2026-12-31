> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PREC fix round 1: delta re-review (Claude Opus 5.5)

Agent review under user delegation (decision 112 step 5: delta only; high-risk second reviewer).
Candidate 8b053a6 against 4e49fe2, worktree `.tmp/worktrees/r3-prec`, clean tree at HEAD.
I wrote only this file and scratch under `.tmp/review-prec2-claude/`. The Sol delta review
was not consulted.

## Verdict: PASS

All eight accepted classes are fixed as classes and the changed lines show no blocking
regression. Three P3 findings and five notes follow. None of them blocks, because each one
fails closed or only weakens a test or a claim. The handoff's claim that the 30 SAM
child-process failures are environment-only is confirmed, with one correction: a `.venv`
junction alone would not make them pass (see "Environment classification").

## Fix verification (per accepted item)

| Item | Delta checked | Result |
|---|---|---|
| Sol F1 P1 SAM provenance | `reviewed_placement.py:871-879`, `sam3_service.py:637` now use `configured_tf32`; `SamProvenance.tf32` required; all `SamProvenance(` sites and the five equality consumers (support_assembly 797, support_preview 508/665, reviewed_placement 573, reviewed_authorizations 867) swept | Fixed. Both builders share one factory. External expectations stay operator-supplied (`_preview_sam_provenance`). |
| Claude F1 knowledge TF32 identity | `knowledge_production.py:1768`; defaults removed from `EmbeddingPromptIdentity`, both factories and `ManagedEmbeddingSettings` | Fixed. All four src callers pass the flag. A missing argument is now a TypeError. |
| Sol F2 native BF16 | `resources.validate_device_dtype` (`including_emulation=False`, strict `is True`, selected-device context) called before every loader: SDXL `local_editor.py:505`, SAM `sam3_adapter.py:136`, safetensors `editor_safetensors.py:918`, WeeLLM `resources.exact_weellm_dtype`, both embedding `_validate_libraries` | Fixed. Probe: native, emulation-only, truthy non-bool, raising API, non-CUDA device and CPU routes all behave as documented. |
| Sol F3 / Claude N1 overrides | `tf32_environment` / `validate_tf32_environment`; pre-load and per-operation checks; recorded in candidate, SAM and embedding evidence | Fixed. The 24-case probe matrix matches the stated rule. Unknown values (including `""`) refuse. |
| Sol F4 restoration | `_precision_snapshot` / `_restore_precision` (`resources.py:445-465`) | Fixed for the legacy mode. A fresh-process probe confirms that `medium` is restored exactly under both policies. Mixed legacy/new-API baselines refuse before any change. Residual: N-A and N-B. |
| Sol F5 YAML duplicates | `UniqueKeySafeLoader` (`config.py:298-338`); six duplicate triplets removed | Fixed. All 40 tracked YAML files parse, and no precision key is declared twice. Residual: P3-1 and P3-2. |
| Sol F6 SDXL callers | `cli.py:1176-1218`, `editor_concurrency_smoke.py:388-396`, `editor_smoke.py:72-80`; verifier arguments required, digest syntax checked first | Fixed. Canonical acquisition now refuses alternate identities instead of substituting them. |
| Claude F2 SDXL cast | `sdxl_stored_dtypes` reads the verified selected headers; `TorchExecutionPrecision` binds `stored_dtypes` and `weights_cast`; FLUX/Qwen use the safetensors proof; GGUF is null/null | Fixed. The validator refuses a cast that contradicts the stored dtypes. Mutant R2 is killed. |
| Claude F3 load-time recheck | `test_sdxl_load_rechecks_selected_manifest_before_pipeline` (variant, digest, disk) | Fixed (the author's M7 is killed). |

## Findings (all P3, non-blocking)

### P3-1 (reproduced): a malformed merge raises a raw TypeError instead of ConfigurationError

- **Bug class:** the parser's error contract leaks a non-YAML exception (failure path).
- **Location:** `src/image_correction/config.py:331`. `key.value in precision_keys` runs after
  `flatten_mapping`. For a merged mapping that has a sequence key, `key.value` is a list,
  and `list in set` raises TypeError. `load_runtime_settings` (`config.py:6373`) catches only
  OSError, ProjectPathError, UnicodeError and YAMLError.
- **Steps:** create `<root>/configs/bad.yaml` with the content
  `service_profile: null\nc:\n  <<: &b {? [k] : 1}\n`, then call
  `load_runtime_settings('configs/bad.yaml', <root>)`
  (`reports/yaml-loader-probe.txt`).
- **Observed:** `builtins.TypeError: unhashable type: 'list'`. **Expected:**
  `ConfigurationError("configuration could not be loaded")`, which is what the sibling
  duplicate case returns.
- **Impact:** fails closed. CLI callers that catch ConfigurationError print a traceback
  instead of the precise setup error.
- **Minimal fix:** in the second pass, check `isinstance(key, yaml.ScalarNode)`, or raise
  ConstructorError for any non-scalar key.
- **Sibling sweep:** a direct sequence key, a mapping key, a merged-list conflict and a null
  key all raise ConstructorError. Only the merged-sequence-key form leaks.

### P3-2 (reproduced by mutant): rejection of non-precision duplicate keys is untested

- **Bug class:** a safety control with no test (test adequacy). This is the same class as
  round-1 F3.
- **Location:** `config.py:314`. This first-pass check is the only guard against physical
  duplicates of keys other than the five precision keys (for example `gpu_id` written twice
  is otherwise silently last-wins).
- **Steps:** mutant R3 replaces `if len(keys) != len(unique):` with `if False:` on a copied
  tree. Run `test_r3_precision_fix1.py` and `test_config.py -k "yaml or duplicate or merge or
  profiles"`.
- **Observed:** 75 passed, so the mutant survives. The property test samples only precision
  keys, and the second pass catches those keys anyway.
- **Minimal fix:** add one non-precision physical duplicate case at `load_runtime_settings`.

### P3-3 (reproduced): the "exact restoration" claim is slightly too strong

- **Location:** `resources.py:460,495`; N065 says restoration is "exact ... including
  CPU/MKLDNN state".
- **Observed (`reports/tf32-restore-probe.jsonl`, fresh real CPU Torch 2.14 processes):**
  from the default state, `cuda.matmul.fp32_precision` and `mkldnn.matmul.fp32_precision`
  change from `none` (inherit) to explicit `ieee` after the scope. The legacy mode and the
  effective precision are unchanged.
- **Impact:** a later change to the global `torch.backends.fp32_precision` would no longer
  be inherited by these two backends. No code in this project does that, so there is no
  wrong result today.
- **Minimal fix:** either snapshot and restore the per-backend `fp32_precision` values, or
  reword N065 to "restores the legacy matmul mode and cuDNN flag".

## Non-blocking notes

- **N-A (policy semantics):** with `allow_tf32: true`, `set_float32_matmul_precision("high")`
  now also sets `mkldnn.matmul.fp32_precision = "tf32"` (probe inside-state). Attempt 1
  changed only CUDA matmul. On CPUs whose oneDNN supports TF32 fpmath, this affects CPU
  matmuls, for example a CPU managed embedding with TF32 allowed. The evidence keys name
  only CUDA and cuDNN. Document this in N065 or record the MKLDNN mode.
- **N-B:** baselines set through the mixed legacy/new API, or with split cuDNN conv/rnn
  flags, now refuse all scoped work. This is a deliberate fail-closed choice, but a
  co-resident library that uses the new API would block the service. N065 should state it.
- **N-C (contract break):** `SamProvenance.tf32` and `TorchExecutionPrecision.stored_dtypes`
  and `weights_cast` are now required. SAM records persisted before R3-PREC no longer parse.
  This is a refusal, not a wrong result. No tracked data file contains such records (git
  grep). Operator-written `expected_external_sam_provenance` values must now include the
  remote's three flags; all tracked profiles use null.
- **N-D:** external segmentation must now declare `allow_tf32: false`, a local setting it is
  forbidden to enable. This is harmless and consistent with the explicit-declaration rule.
- **N-E (unchanged file):** `configs/external-sglang-qwen-image-2-1.example.yaml` fails
  schema validation ("Qwen Images Edit route requires its explicit prompt contract"). This
  is unrelated to the delta, and the file is unchanged since 3312090. It is a separate PM
  item.

## Environment classification of the 30 SAM child-process tests

The cause is the environment, not the code. I created no `.venv` or junction.

| Group | First failure point (unchanged code) | Probe | Result |
|---|---|---|---|
| 10 `test_sam3_worker.py` | `sam3_worker.py:63-67` requires `sys.prefix == <worktree>/.venv` | An in-process plugin patched only `sys.prefix` and `sam3_process.project_python` | All 17 worker tests pass (`reports/worker-venv-guard-probe.txt`) |
| 20 `test_sam3_process.py` | `sam3_process.py:176` and `sam3_process_ownership.py:566` require `<worktree>/.venv/Scripts/python.exe` | Root-venv identity redirected to the canonical venv; every other ownership check still runs | Second environment cause: the fixture child imports `image_correction` from the canonical venv's editable install, which is the **main checkout** `src` (no `tf32` field), and crashes with `extra_forbidden` (child log) |
| same | the above, plus child `PYTHONPATH=<worktree>/src` | `reports/process-guard-probe.txt` | All 48 process tests pass |

**PM consequence:** a `.venv` junction to the canonical environment is not enough. The child
would still import the main checkout. Run these tests after integration on main, or give the
child the worktree source. `tests/fixtures/sam3_worker_fixture.py` does not assert its import
origin (CLAUDE.md section 4). That is unchanged test code and a residual.

## Coverage table

| Dimension | How checked | Result |
|---|---|---|
| Research evidence table | Read the fix-round table; verified the Torch 2.14 restore and override behaviour with real CPU Torch | Present; consistent apart from P3-3 and N-A |
| Correctness of the 8 classes | Diff reading, caller sweeps (grep of every builder, verifier and identity factory), probes | All fixed |
| Edge and failure paths | YAML edge matrix (11 cases), override matrix (24), BF16 gate doubles (7), contract validators (8) | P3-1 only |
| Evidence binding | `TorchExecutionPrecision`/`SamResponse` validators, header-derived casts, provenance equality consumers | Correct; N-C |
| Configuration audit | Audit rows against code; all 40 YAML files loaded with the new loader and schema | Rows hold; only the unrelated N-E failure |
| Lifecycle and cleanup | Load paths: refusals happen before model or handle creation; SDXL unloads on setup failure; scope restores on exception (author's real-CPU test plus my probe) | No regression |
| Concurrency | Same-policy overlap / conflict refusal unchanged; the environment recheck runs inside the lock | No regression |
| Security and secrets | Diff inspection; no credential, network or path-containment change | None |
| Platform | Native Windows CPU only | Linux not_run |
| Tests and mutants | Delta test files, explore-profile properties, 3 mutants | P3-2 |
| Docs | N065, implementation-notes, lessons | P3-3 and N-A wording |

## Checks run

Canonical `.venv` Python with `-B -s -X faulthandler`, `PYTHONNOUSERSITE=1`,
`PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath=<worktree>/src`, and TEMP/TMP,
basetemp, cache and Hypothesis storage under the scratch directory. The import origin was
asserted as `<worktree>/src/image_correction`.

| Check | Class | Result |
|---|---|---|
| The 35 changed test files minus the 30 environment-blocked nodes, `-n 2` | unit / mock_contract | 1946 passed, 11 skipped, 165.8 s (`reports/delta-tests.txt`) |
| Fix-round property tests, `--hypothesis-profile=explore` | property | 3 passed |
| SAM worker and process tests with environment-only guards redirected | mock_contract (subprocess, faulthandler) | 17 + 48 passed |
| TF32 restoration in fresh processes, 6 baselines x 2 policies | CPU live (Torch flags only) | see P3-3, N-A, N-B |
| Contract, override, YAML and BF16-gate probe | unit probe | see above (`reports/contracts-probe.txt`) |
| Profile load sweep | config probe | 40/40 parse; 1 unrelated schema failure (N-E) |
| Mutants R1 (NVIDIA 0 rule), R2 (cast any to all), R3 (YAML first pass) | mutation | killed, killed, survived (`reports/mutants.json`) |

**not_run:** Ruff/mypy (author clean, no concrete suspicion); full suite (worktree rule);
the author's mutant replays (unchanged targets); Linux; GPU, model load, live overrides on
a real cuBLAS; WeeLLM selected-commit qualification; quality and performance.

## Handoff

- **Current status:** REVIEWING. Delta re-review: PASS, with P3-1..3 and notes N-A..N-E as
  residuals.
- **What was already done:** every accepted finding was verified as fixed by class; the
  environment classification of the 30 failures was reproduced; probes and mutants ran.
  Scratch was cleaned except the cited reports and probe scripts.
- **What the next agent must do:** the PM merges this review with the Sol delta review. It
  records P3-1..3 and N-A..N-E as residuals or folds them into one small follow-up. It runs
  the 30 SAM process/worker tests once on the integrated main with the root `.venv`, and
  fixes or tracks N-E separately.
- **What must not be repeated:** do not rerun the delta selection or my probes for these
  bytes. Do not try a `.venv` junction alone for the SAM child tests, because the child would
  import the main checkout.
