> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GPU-PREFLIGHT: shared CPU live-run preflight (decision 337(2); R-254, R-255)

- **Role:** `sonnet-gpu-preflight`, implementer, Claude Sonnet 5.5, effort high. Worktree `.tmp/worktrees/r3-gpu-preflight`, branch `r3-gpu-preflight-20261015`, base `c2b90ee6`.
- **Trivial:** no. **State:** implemented and self-reviewed; ready for review. Nothing committed.
- **Research required before code:** answered below from code inspection (labelled); no external source needed.

## Step 0

### 1. Unknowns and failure modes

Evidence read: `scripts/*.py` argparse and `--confirm-live` gates, `config.py:10569` (`load_runtime_settings`), `resources.py:1143` (`initialize_owned_torch_precision`), `gpu_lease.py`, the verifiers in `*_artifacts.py`, `scripts/check_evidence_composition.py`, `docs/gpu-execution.md`, `tests/CPU_GPU_TEST_PLAN.md`, `tasks/LESSONS_LEARNED.md:33`.

| # | Unknown / failure mode | Finding (code inspection unless marked assumption) |
|---|---|---|
| U1 | Which entry points run on GPU next round | Script entry points with a live gate: `sam_count_dump.py` (`run`), `count_verifier_qualification.py` (`run`), `generation_batch_measure.py`, `qwen21_generation_smoke.py`, `qwen21_condition_size_compare.py`, `wp10_vlm_live_requalification.py` (`stages`), `wp13_qwen_live.py` (`run`), `wp8_editor_comparison.py` (`run-phase --confirm-live`), `r3_e2e/run_generation_e2e.py`, `r3_e2e/generate_count_sets.py` (spawns the editor listener). Cloud only, no GPU: `wp9_gemini_diagnostic.py`, `claude_vlm_smoke.py` (paid-call guard only). Not yet read (to do in step 1): `preservation_label_round.py`, `generation_batch_measure.py` internals, and the `python -m image_correction ...` smokes (`editor_smoke`, `flux2_smoke`, `sam3` smoke, `dino_smoke`, `embedding_live_smoke`, `b3_cluster_smoke`, `editor_concurrency_smoke`, `correction-serve`/`editor-serve`). |
| U2 | Verifiers that exist, and which load a model | All verify on disk and load no model: `verify_sam3_snapshot`, `verify_flux2_artifact_bundle`, `verify_sdxl_inpaint_snapshot`, `verify_qwen_artifact_pair`, `verify_qwen21_components`/`runtime_bundle`, `verify_embeddinggemma2_snapshot`, `verify_qwen3_embedding_snapshot`, `verify_fp16_evidence` (DINO). They go through `ArtifactBootstrapper.verify` with a rejecting downloader. `verify_qwen21_runtime_components` and `verify_runtime_identity` need a pipeline, so they are excluded. **Cost:** `check_evidence_composition.py` states it "re-hashes the full component set"; multi-GB SHA-256 takes minutes, not seconds. Assumption until measured on the local snapshots. |
| U3 | Precision ownership today | Runtime: `initialize_owned_torch_precision(policies, entrypoint)` with `entrypoint` in `PRECISION_ENTRYPOINTS`; policy is the profile's `allow_tf32` (strict bool). It imports torch, so the preflight must not call it. The preflight can check: all configured `allow_tf32` values agree; the run kind's entry point is a registered precision owner. It cannot prove from outside that the script calls ownership before model load. That proof is a per-entry-point test that runs unowned (no autouse fixture), as in LESSONS_LEARNED:33. |
| U4 | Multi-service runs (correction + VLM + SAM over HTTP) | Remote services are separate hosts. Preflight checks local config only: HTTPS URL shape, key-file existence (`stat`, never read), pinned remote identity fields present. Reachability and remote artifacts are reported `not_checked`, never `pass` (no network allowed). |
| U5 | Lease / resident process, Windows and Linux | `GpuLeaseManager` uses OS locks (`msvcrt.locking` / `fcntl.flock`) on files in a lease directory. A read-only probe is not possible without taking the lock. Resident GPU processes: `nvidia-smi --query-compute-apps` (already used in `editor_process.py:406`, `b3_cluster_smoke.py:1615`); absent `nvidia-smi` must be `not_checked` with a reason, not a pass or a crash. `psutil` is not in the requirement files (grep empty). |
| U6 | Evidence-hash scope impact | Hash scopes are explicit file tuples per qualification (`SERVICE_IMPLEMENTATION_FILES`, `_IMPLEMENTATION_FILES`, `GLOBAL_EDIT_IMPLEMENTATION_FILES`, `gemini_reference_smoke._implementation_hash`). `scripts/*` are not in them (to verify per file in step 1). Editing any `src/image_correction/*_smoke.py`/service module, or adding a field to `config.py` that enters a configuration digest, would stale bound evidence. A new standalone module is outside every scope unless imported by a scoped file. |
| U7 | False refusals on a valid run | `.tmp` config is refused by the loader on purpose (`approved_directories={"configs"}`): the preflight must repeat the loader's own message with the fix, not relax it. Others: Windows junction/case differences in containment; an output dir the run itself creates (fresh means absent or empty, per run kind); optional components not used by the run kind; keys needed only for cloud routes the run does not take. Each check is scoped by run kind. |
| U8 | Hook / CI readers | `tests/unit/test_process_origin.py` sweeps `src` and `scripts` for launchers; new script must pin origin. Doc budgets in `doc_budgets.json` constrain `docs/gpu-execution.md` edits. `configs/README.md` and `scripts/README.md` need rows. |

### 2. Questions (ranked by impact, each with a proposed answer)

1. **Where does the profile switch live?** Adding a field to the runtime profile (`config.py`) changes the schema and may change configuration digests, which would stale bound evidence. *Proposal:* a separate tracked file `configs/preflight/<run-kind>.example.yaml` (`enabled` required, no default; plus hash mode, lease policy, required key-file names). Each entry point loads it through a new loader; a missing file or field is refused. No `config.py` change, so no digest churn. Entry points get one new required `--preflight-profile` argument. Is a new required argument on the runbook commands acceptable?
2. **Hash cost.** Full SHA-256 of every artifact is the only honest "pinned hash" check but takes minutes for FLUX/Qwen. *Proposal:* profile value `artifact_check: full | size_and_manifest`. The table prints which was done; `size_and_manifest` is labelled "hash not verified". Committed example profiles use `full`. I will measure the real time on the local SAM snapshot (CPU, read-only) and report it. OK?
3. **Call sites inside `src/` smokes** (`editor_smoke`, `flux2_smoke`, `b3_cluster_smoke`, ...) are in evidence hash scopes. *Proposal:* wire the call only into `scripts/` entry points and `cli.py`-level launchers outside every scope (verified file by file). For in-scope `python -m` smokes, `docs/gpu-execution.md` makes the command step 1 and the list names them as "not wired in-process, to avoid staling evidence". Alternative: wire them and list the stale evidence for a rebind. Which?
4. **Lease probe.** *Proposal:* the preflight takes and immediately releases a non-blocking lease on the configured GPU ids via `GpuLeaseManager` (the only reliable cross-OS check), plus an `nvidia-smi` compute-app listing (`not_checked` if absent). It writes only the lease lock files the services already create. Acceptable, or must the preflight be strictly read-only (then lease = `not_checked`)?
5. **Output freshness per run kind.** *Proposal:* each run kind declares how its output path is derived from its own profile or arguments (SAM dump: sweep profile output; WP8: `--run-root`); fresh = absent, or an empty directory the run owns. Confirm that an existing non-empty output must always fail (never "resume").

### 3. Plan

**Exists:** loader with project-root containment; artifact verifiers (no model load); `GpuLeaseManager`; `initialize_owned_torch_precision`; `check_evidence_composition.py` (hashes, no model, per-profile table) as precedent.
**Missing:** the shared module, the preflight profile, the script, call sites, tests, docs.

Steps (two-line summary each in `## Steps` after approval):
1. Read the remaining entry points; table of call site, scope impact, run kind (U1, U6). Measure the verifier time on a local snapshot.
2. `src/image_correction/gpu_preflight.py` and `gpu_preflight_profile.py`: check registry keyed by run kind, a result table, named failure reasons, exit code. Reuses `load_runtime_settings` and the verifiers; no duplicate checks; imports no torch.
3. `scripts/gpu_preflight.py --profile <p> --run <kind>`; pass/fail table; exit non-zero.
4. Example preflight profiles under `configs/preflight/`; call in each entry point (before model load or paid call) behind `enabled`.
5. Tests: one fail-closed test per check with its named reason; non-default override and refusal tests per profile field; per-entry-point test that the preflight runs first and an unowned-process run owns precision; Hypothesis property for the table/exit-code invariant (any failed check gives non-zero exit).
6. Mutation: remove the artifact-hash check (and 2 more on changed lines); focused tests, `-n 2`, scratch copy.
7. Docs once: `docs/gpu-execution.md` (step 1 of every GPU run), `scripts/README.md`, `configs/README.md`, `docs/note/` index row if a note is added. Configuration audit filled. Ruff, flake8, mypy (win32, linux) once each. Cleanup of `.tmp/r3-gpu-preflight`.

**Finish check (maps to Done 1-4):** the script passes on the tracked example profile with doubles; each entry point listed in U1 (minus Q3 exceptions) calls it first (tests); each check has a failing test with a named reason; the hash-check mutant is killed; `docs/gpu-execution.md` names step 1. Stale evidence list: expected empty if Q1 and Q3 are accepted as proposed.

## PM answers (2026-10-15)

Q1 separate `configs/preflight/<run-kind>.example.yaml`, `enabled` required, `config.py` untouched, required `--preflight-profile`; Q2 `artifact_check: full | size_and_manifest`, measure time; Q3 wire `scripts/` only, list `src/` smokes in docs; Q4 zero-wait lease try-acquire, read-only `nvidia-smi`, `not_checked` when absent, never stop a process; Q5 non-empty output fails unless the entry point has its own resume flag (identity checked).

## Configuration impact

New, all in the preflight profile `gpu-preflight-profile/1` (`src/image_correction/gpu_preflight_profile.py`); `config.py` and every runtime-profile digest are untouched: `enabled`, `run_kind`, `runtime_profiles`, `artifact_groups`, `artifact_check`, `outputs`, `required_credentials`, `gpu.{gpu_ids, lease_directory, nvidia_smi, nvidia_smi_timeout_seconds, max_used_memory_mib, allowed_resident_processes}`. Ten tracked examples in `configs/preflight/`. Each entry point gets `--preflight-profile` (required; optional only where a CPU mode precedes the GPU mode, which then refuses `None`). Standalone script: `--project-root`, `--profile`, `--run`.

## Steps

1. **Entry-point survey and call-site table.** Read all ten scripts; the table below lists each call site, run kind and evidence-scope impact (none of the ten scripts is in a hash-scope tuple; two whole-package hashes change, see Stale evidence).
   SAM snapshot (3.3 GB) read-only timing: `full` 2.73 s (probably warm cache), `size_and_manifest` 0.02 s.
2. **Shared module.** `gpu_preflight.py` (checks, `RUN_KINDS`, `RunBinding`, `run_preflight`, `enforce_preflight`, size-only context manager that swaps `model_artifacts._verify_file` only) and `gpu_preflight_profile.py` (strict pydantic model, 64 KiB bound). Reuses the production loader and verifiers; imports no torch; precision ownership is a static AST check on the run script.
3. **Script.** `scripts/gpu_preflight.py --profile <p> --run <kind>` prints the table (`PREFLIGHT PASS|FAIL`) and exits 0 or 2; the probes are real (zero-wait lease, read-only `nvidia-smi`).
4. **Profiles and call sites.** Ten `configs/preflight/*.example.yaml` (all `artifact_check: full`); the ten entry points call `enforce_preflight` before the first model load, listener start or paid call. Seven existing test files use the labelled gate double `tests/unit/gpu_preflight_support.py`.
5. **Tests.** `test_gpu_preflight.py` (named reason per check, every profile field's refusal and override, two Hypothesis properties, the real zero-wait lease test, hash-tampering test) and `test_gpu_preflight_entry_points.py` (AST: one `RunBinding` per kind, gate before the first heavy call, examples load, precision owners call the owner, conftest does not hide ownership; real-gate refusals; the script on tracked examples with probe doubles, exit 0 and exit 2).
6. **Mutation.** Nine mutants on `gpu_preflight.py` (list below); M7 survived once, a boundary test was added and it is now killed.
7. **Docs and checks.** `docs/gpu-execution.md` (step 1 section and `src/` smoke table), `tests/CPU_GPU_TEST_PLAN.md`, `scripts/README.md`, `configs/README.md`. The CI-equivalent checks are listed under Checks.

### Call sites

| Entry point (run kind) | Gate placement | In an evidence-hash scope |
|---|---|---|
| `sam_count_dump.py` (`sam_count_dump`) | before the worker/model start in `run` | no |
| `count_verifier_qualification.py` (`count_verifier_qualification`) | before the verifier/model start in `run` | no |
| `generation_batch_measure.py` (`generation_batch_measure`) | before any request | no (named in a `generation_registry.py` docstring and message only) |
| `qwen21_generation_smoke.py` (`qwen21_generation_smoke`) | before any request | no |
| `qwen21_condition_size_compare.py` (`qwen21_condition_size_compare`) | GPU mode only; `--preflight-size` keeps working without it | no |
| `wp10_vlm_live_requalification.py` (`wp10_vlm_live_requalification`) | before the VLM start | no |
| `wp13_qwen_live.py` (`wp13_qwen_live`) | before the VLM start | no |
| `wp8_editor_comparison.py` (`wp8_editor_comparison`) | every live phase | yes: `wp8_evaluation.HARNESS_SCRIPT` is hashed into the WP8 implementation closure |
| `r3_e2e/run_generation_e2e.py` (`r3_e2e_generation`) | before the first request | no |
| `r3_e2e/generate_count_sets.py` (`r3_e2e_count_sets`) | before the editor listener; resume checks `_resume_identity` | no |

### Stale evidence

No `src/image_correction/*.py` module was edited; two modules were added. Two digests cover the whole package or the harness script, so they change:
- `wp8_evaluation.implementation_closure` (every package module, plus `scripts/wp8_editor_comparison.py`): a WP8 run frozen before this branch stops at its next phase; start it from a fresh freeze. Sealed `wp8-final-*` reports are history and are not resumed.
- `reviewed_placement.placement_implementation_sha256` (whole package): placement proposals bound to a digest from before this branch need a new proposal (the docstring states no historical proposal is rebound). Every source addition in this round changes it.

`image_generation.implementation_files` follows imports from fixed seeds; nothing there imports the new modules, so it is unchanged. `tests/unit/test_evidence_hash_scopes.py` passes.

## Completion report

### Research evidence

| External claim | Source / evidence | Status |
|---|---|---|
| `nvidia-smi --query-gpu` / `--query-compute-apps` and `--format=csv,noheader,nounits` | existing project use (`editor_process.py`, `b3_cluster_smoke.py`); parser tests with doubles | code inspection; live run `not_run` (`nvidia-smi` exits 255 in this environment and is reported as `nvidia_smi_unavailable`) |
| `GpuLeaseManager.acquire` raises `GpuLeaseConflictError` when held | `gpu_lease.py:530`; real two-handle test in `test_gpu_preflight.py` | tested |
| Loader and verifiers reused unchanged | `config.load_runtime_settings`, `model_artifacts._verify_file` (only swapped inside the context manager) | tested, including restore |

### Configuration audit

Every row has an example in `configs/preflight/*.example.yaml`; tests are in `tests/unit/test_gpu_preflight.py` unless named.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Preflight on/off | `enabled` | required strict bool; `false` refused | all examples (`true`) | `test_a_disabled_preflight_profile_is_refused_by_name`, `test_a_missing_preflight_profile_is_refused_by_name_never_skipped`; entry-point real-gate refusals | configurable |
| Run kind and binding | `run_kind`, `runtime_profiles`, `outputs`, `gpu.gpu_ids` | must equal the entry point's `RunBinding`; `gpu_ids` are compared with the GPUs the run really uses (`runtime_gpu_ids`), and a local-model run refuses an empty or undeclared list | all examples | `test_a_profile_that_differs_from_the_entry_point_run_is_refused`; per local-GPU kind: `test_a_local_gpu_run_with_empty_wrong_or_undeclared_gpu_ids_is_refused`, `test_the_runtime_profiles_gpus_bind_the_lease_and_resident_checks` | configurable |
| Artifact groups | `artifact_groups` | literal set, must cover the run kind's groups | SAM/editor/VLM examples | `test_a_profile_that_differs_from_the_entry_point_run_is_refused`; `test_a_group_with_no_verifier_or_no_configuration_is_refused` | configurable |
| Hash mode | `artifact_check` | `full` or `size_and_manifest` | all `full` | `test_the_artifact_hash_check_catches_same_size_tampering` (both modes) | configurable |
| Key files | `required_credentials` | `[A-Za-z0-9][A-Za-z0-9_.:-]{0,191}` (every key the loader produces, route keys included; protocol-bound parser limit); file existence only | none of the tracked examples requires one (`required_credentials: []`); the credential tests build their own | `test_a_required_key_file_must_exist_and_its_content_is_never_read`, `test_every_credential_key_the_loader_can_produce_can_be_required`, `test_a_malformed_credential_name_is_refused_at_profile_load` | configurable |
| GPU ids | `gpu.gpu_ids` | non-negative ints, unique; empty for HTTP-client kinds | per example | `test_a_run_without_a_local_model_must_declare_no_gpu`, `test_a_selected_gpu_that_is_not_visible_is_refused` | configurable |
| Lease directory | `gpu.lease_directory` | project-relative, under `.tmp` | `.tmp/gpu-leases` | `test_the_lease_directory_override_is_used`; invalid values in the 19-value refusal test | configurable |
| `nvidia-smi` requirement and timeout | `gpu.nvidia_smi`, `gpu.nvidia_smi_timeout_seconds` | `required`/`optional`; finite and positive, no source ceiling | per example | `test_nvidia_smi_required_fails_and_optional_is_not_checked`; `test_large_deployment_values_are_the_profiles_choice_not_a_source_ceiling` | configurable |
| Resident memory limit | `gpu.max_used_memory_mib` | non-negative int, no source ceiling | per example | `test_memory_in_use_above_the_profile_limit_is_refused`, `test_the_memory_limit_is_inclusive_at_its_boundary` | configurable |
| Allowed resident processes | `gpu.allowed_resident_processes` | name pattern | per example | `test_a_resident_gpu_process_is_refused_unless_the_profile_allows_it`, `test_a_resident_process_with_an_unreported_name_fails_closed` (unreported names are never allowed) | configurable |
| Resume | entry point's own explicit resume flag, passed through; `generate_count_sets --resume` (new, off by default, PM decision) | identity must match; without the flag a non-empty output is refused by the script and by the preflight | n/a (command-line flag; runbook shows both cycles) | `test_an_existing_output_is_refused_unless_the_entry_point_resumes`; `test_the_count_set_generator_continues_an_existing_output_only_under_resume` (refusal and override); `test_the_preflight_refuses_a_non_empty_count_set_output_unless_resume_names_its_set`; count-set `_resume_identity` test | configurable |

Retained literals: `PROFILE_SCHEMA` (protocol-bound); `MAX_PROFILE_BYTES` 65,536, path length 512, at most 16 runtime profiles (protocol-bound parser limits); `PROFILE_DIRECTORIES`/`RUNTIME_PROFILE_DIRECTORIES` `configs` and `OUTPUT_DIRECTORIES` `runs` (safety-bound containment, same as the production loader); `EXIT_REFUSED` 2 (protocol-bound); the scrubbed-environment variable names and the two `nvidia-smi` query strings (protocol-bound); `RUN_KINDS` (artifact-bound: which groups and precision owner modules each entry point uses, checked against the scripts by AST tests); the `.py` suffix on owner modules lives in code, not in a tuple (artifact-bound). The earlier ceilings on timeout, memory and GPU index were removed as source clamps (decision 315). Defects: none known.

### Checks (each once on the final bytes unless stated)

- `ruff check` (25 touched `.py` files): `All checks passed!`. `ruff format --check`: `25 files already formatted`. `flake8` on the 23 touched `.py` files: no output. `mypy` (CI configuration, 298 files): `Success: no issues found in 298 source files` for `--platform win32` and `--platform linux`; after the last edit (source ceilings removed) `mypy` on `gpu_preflight_profile.py`, `gpu_preflight.py` and `test_gpu_preflight.py`: success.
- Tests (`test_slot.py`, `-n 2`): final run on the final bytes: 1230 passed (the two new files, `test_evidence_hash_scopes.py` and the seven updated test files). An aliased import of the owner function failed a test during development; the check is fail-closed by design, so the test source now uses the real name.
- Mutants (scratch copy, `tests/unit/test_gpu_preflight.py`, `-x -n 2`):

| Mutant | Result |
|---|---|
| M1 hash check removed (`full` runs size-only) | killed: `test_the_artifact_hash_check_catches_same_size_tampering` |
| M2 fresh-output check removed | killed: `test_an_existing_output_is_refused_unless_the_entry_point_resumes[file]` |
| M3 binding comparison removed | killed: `test_a_profile_that_differs_from_the_entry_point_run_is_refused` |
| M4 lease conflict not caught | killed: `test_a_held_gpu_lease_is_reported_busy_without_waiting_or_stealing` |
| M5 precision owner not checked | killed: `test_a_run_script_that_does_not_own_the_precision_is_refused` |
| M6 key-file existence not checked | killed: `test_a_required_key_file_must_exist_and_its_content_is_never_read` |
| M7 memory limit `+ 1` | survived once, boundary test added, then killed |
| M8 resident process ignored | killed: `test_a_resident_gpu_process_is_refused_unless_the_profile_allows_it` |
| M9 failed row exits 0 | killed: `test_the_exit_code_follows_the_failed_rows` and others |

`not_run`: live preflight with real `nvidia-smi` and a real GPU lease (no GPU here; `nvidia-smi` exits 255); the full suite (the push CI is canonical); Windows+Ubuntu manual dispatch; H200; mutants on `gpu_preflight_profile.py` and on the entry-point wiring (the AST tests are the guard there); a second reviewer round.

### Residual risks

- The `dedicated` try-acquire window: a service that acquires inside the same instant as the preflight probe can see one `gpu_lease_conflict`; inherent to the approved design (documented in `docs/gpu-execution.md`).
- The standalone `scripts/gpu_preflight.py` derives its binding from the profile itself, so its `binding` row proves self-consistency only (documented; the row text says so).
- `--regenerate` and `--edit-fallback` runs of `generate_count_sets` also need `--resume` (they act on an existing output); the runbook says so.
- The lease directory in the preflight profile is not cross-checked with the runtime profile's `gpu_sharing.lease_directory`.
- The safetensors package verifier always hashes, so `size_and_manifest` is not faster for those artifacts.
- The 2.73 s `full` time for SAM was probably measured on a warm cache; a cold read of 3.3 GB will take longer.
- `wp8_editor_comparison` checks the tracked source profiles, not the generated per-run ones.
- `r3_e2e_generation`, `qwen21_generation_smoke` and `generation_batch_measure` are registered as no-local-model kinds (HTTP clients, empty `gpu_ids`); their residents are not checked.
- The `src/` smokes (including `dino_smoke`, `embedding_live_smoke`, `b3_cluster_smoke`, `correction-serve`) are not wired; the dino, embedding and b3 smokes have no artifact group, so their artifacts are unchecked by the preflight.
- `preservation_label_round.py` is CPU only and has no run kind (PM Q3 asked to list it; the docs say so).
- An aliased import of the precision owner function is refused (fail-closed, may need a rename in a future script).

## Fix round 1 (PM, 2026-10-14; two reviews: Opus returned, Gemini accepted with P3s)

Two-line summary per step:

1. **F1 (P2) GPU ids bound to the run.** `runtime_gpu_ids(root, runtime_profiles, groups)` reads the GPUs of the managed local sections (sam3 `segmentation.gpu_ids`, managed-local editors, VLM replica groups); every local-GPU entry point (`count_verifier_qualification`, `qwen21_condition_size_compare`, `wp10`, `wp13`, `wp8`, the standalone script) passes it as `gpu_ids`. `_check_binding` refuses an undeclared (`None`) list, an empty list on either side for a run that loads a local model, and any difference of the sets; tests per local-GPU kind (empty, wrong, undeclared, real held lease busy), an AST test that every local-GPU `RunBinding` declares `gpu_ids`, and `runtime_gpu_ids` tests.
2. **Q5 deviation, PM decision pending user review.** `generate_count_sets` has `--resume` (off by default). Without it a non-empty, symlinked or non-directory image output is refused by the script (`PlanError`) and by the preflight (`output_not_fresh`); with it the preflight checks the manifest names the set. This replaces the unconditional `resume=True` and is a new CLI flag (Q5 said add no new resume semantics; the PM chose this in fix round 1). Runbook: first cycle without `--resume` and with `--preflight-profile`, later cycles with `--resume`.
3. **Unknown residents fail closed.** A compute process on a selected GPU whose name is not allowed (an unreported `[N/A]`, `[Not Found]`, empty or blank name included) fails `gpu_processes` with the name and pid.
4. **Credential names.** `required_credentials` accepts `[A-Za-z0-9][A-Za-z0-9_.:-]{0,191}` so `editor_route:<id>` and `openai_images_route:<id>` can be required; everything else is refused at load.
5. **Gemini P3s.** `_probe_lease` uses the lease as a context manager (released on every path); the compute-apps parser splits with `maxsplit` (a path with a comma stays whole); tests for both. Gemini P3-3 (safetensors always hashes) is informational and already in the row detail.
6. **Opus P3s.** P3-1 and P3-2 are items 2 and 3. P3-3 fixed: a group checked in only some listed profiles is `not_checked` labelled `partly checked`. P3-4 fixed with item 4; the audit row no longer claims cloud-route examples. P3-5 fixed: `OSError` from `iterdir()`, `exists()` or `is_file()` becomes `output_unreadable` or `credential_missing` (test). P3-6: documented, residual. P3-7: the `binding` row text and the docs say the standalone script derives its binding from the profile; residual.

Checks on the final bytes: `ruff format --check`: `11 files already formatted`; `ruff check`: `All checks passed!`; `flake8` (11 `.py` files): no output; `mypy` CI configuration win32 and linux: `Success: no issues found in 298 source files` for each. Tests (`test_slot.py`, `-n 2`): `test_gpu_preflight.py`, `test_gpu_preflight_entry_points.py`, `test_evidence_hash_scopes.py`, `test_count_set_generation.py`, `test_process_origin.py`: 416 passed; `test_sam_count_dump.py`, `test_qwen_condition_size.py`, `test_wp10_requalification_script.py`, `test_wp13_qwen_live.py`, `test_wp8_editor_comparison_script.py`: 242 passed.

Mutants on the F1 refusal (scratch copy, `test_gpu_preflight.py -x -n 2`, filtered to the F1 tests): F1-M1 undeclared-`None` refusal removed: killed; F1-M2 empty-ids refusal removed: killed; F1-M3 `gpu_ids` set comparison removed: killed.

Stale evidence: unchanged (`wp8_evaluation.implementation_closure`, `reviewed_placement.placement_implementation_sha256`); this round edits `scripts/wp8_editor_comparison.py` (already in the first list) and the two new modules. `test_evidence_hash_scopes.py` passes.

`not_run`: live preflight with real `nvidia-smi` and GPU lease; the full suite; Windows+Ubuntu dispatch; mutants on `runtime_gpu_ids` and on the `--resume` guard (covered by direct tests only); a re-review.

## Handoff

- **Current status:** implementation, tests, docs and checks complete in the worktree; nothing committed (the PM commits). No process left running; scratch under `.tmp/r3-gpu-preflight` and `.tmp/gpu-leases` removed.
- **What was already done:** everything above, including fix round 1.
- **What the next agent must do:** review once (single pass), commit, run the push CI; if WP8 or placement evidence is in flight, refreeze it (Stale evidence); do a live preflight on the user's GPU host.
- **What must not be repeated:** the mutation round, the SAM timing, the entry-point survey.
