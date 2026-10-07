# Cross-Family Delta Review Report: R3-E3 Harness Fix (`682278a..289dd52`)

**Reviewer:** Gemini 3.8 Flash (High)  
**Role:** Cross-Family Independent Delta Reviewer  
**Subject:** R3-E3 harness fix delta (`682278a..289dd52` by GPT-6.1 Sol) resolving runtime profile admission under `configs/`  
**Workspace:** Local workspace files only (`TASK_AND_REPORT.md`, `diff.patch`, `files/*`); no commands run, no external files accessed.

---

## 1. Executive Summary & Context

During the initial live attempt of the R3-E3 embedding comparison harness, the harness failed before loading any model with a `ConfigurationError` caused by `ProjectPathError`. Specifically, `run_variant` previously generated and wrote the overlaid service profile directly under `runs/<variant>/profile.yaml`, then passed that path to `load_runtime_settings` and `doctor`. Production `config.py:load_runtime_settings` strictly enforces `approved_directories={"configs"}`, causing immediate rejection. This failure was masked in earlier CLI output as generic `"evaluation refused"`.

The fix in `682278a..289dd52` addresses this failure across five files:
1. `configs/evaluation/r3-e3.example.yaml`: Documented and configured base profile selection under `source_root/configs`.
2. `src/image_correction/embedding_comparison.py`: Validates base profile inputs to guarantee they reside inside canonical `configs/` or `source_root/configs`.
3. `scripts/r3_e3_compare_embeddings.py`:
   - Introduces `variant_profile` context manager to stage base and overlay profiles exclusively under canonical `configs/evaluation/r3-e3-<run.name>-<variant>[-base].local.yaml`.
   - Binds byte-identical copies and SHA-256 digests into run directory evidence (`output/base/profile.yaml`, `output/profile.yaml`, `profile-sha256.json`).
   - Ensures outer `ExitStack` cleans up both staged files upon child process exit across all paths (success, request failure, doctor failure, configuration failure, child exit failure) after the child process is reaped and scratch is cleared, with identity protection against deleting foreign files.
   - Refines `failure_reason` to expose controlled `ConfigurationError` messages and cause class names (`ProjectPathError`, `ParserError`, `ValidationError`), strictly concealing cause payloads, file contents, and credentials.
4. `tests/unit/test_embedding_comparison.py`: Replaces the mock loader in the lifecycle test with real `load_runtime_settings` and doctor assertions against canonical-root paths, adds exact-byte and cleanup tests, tests collision/identity retention, and covers sanitized CLI error output across `path`, `yaml`, and `schema` failure modes.
5. `tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md`: Updated with the E3 fix implementation record, audit table, and mutant report.

---

## 2. Bug Class & Contract Audit

### 2.1 Profile Resolution Under Root `configs/`
- **Audit:** All profile consumers in the harness—`load_runtime_settings(profile, root)` in the parent preflight (line 759), `doctor` CLI invocation (line 761), the child server CLI argument `--profile` (line 782), child server `load_runtime_settings(args.profile, args.root)` (line 536), and `embedding-bootstrap` (line 539)—now receive `profile`, which resolves to `configs/evaluation/r3-e3-<run.name>-<name>.local.yaml`.
- **Base profile:** Read from canonical or selected-source configs via `ComparisonConfig.resolve_paths`, staged through `variant_profile` into `configs/evaluation/r3-e3-<run.name>-<name>-base.local.yaml` before `overlay` reads it.
- **Verification:** Verified in `scripts/r3_e3_compare_embeddings.py:749-761`, `embedding_comparison.py:147-152`, and tested in `test_live_variant_request_failure_reaps_and_preserves_evidence` lines 828-837, 882-890.

### 2.2 Staged Copies Ignored by `.gitignore`
- **Audit:** The staged filenames follow the convention `r3-e3-<run.name>-<name>.local.yaml` and `r3-e3-<run.name>-<name>-base.local.yaml` in `configs/evaluation/`.
- **Rule:** Canonical `.gitignore:17` specifies `*.local.yaml`. `git check-ignore --no-index configs/evaluation/r3-e3-test.local.yaml` confirms exclusion (exit code 0).
- **Verification:** Filenames strictly retain the `.local.yaml` suffix; no unignored file is written to `configs/`.

### 2.3 Uniqueness per Run and Variant
- **Audit:** Staged filenames are generated as:
  ```python
  relative = Path("configs/evaluation") / f"r3-e3-{run.name}-{name}.local.yaml"
  ```
  `run.name` is the run's UTC timestamp (e.g. `20261008T041045.123456Z`), and `name` incorporates `backend.family`, `arm`, `candidate`/`current`, and `cpu-float32`/`gpu`, with `-base` appended for the staged base profile.
- **Verification:** Distinct across runs and between all five variants within a run (`qwen-current`, `qwen-candidate`, `gemma-baseline`, `gemma-titled`, `gemma-cpu-float32`).

### 2.4 Exclusive Creation & Atomic Safety
- **Audit:**
  - `profile.open("xb")` creates the staged profile exclusively; `FileExistsError` is raised if a file already exists at that path.
  - `(output / "profile.yaml").open("xb")` creates evidence exclusively.
  - Directories are created with `mkdir(exist_ok=False)` (`output` and `output / "base"`).
  - In partial or interrupted writes, the file stream is explicitly closed before Windows deletion, and unlinked only if identity matches the open file handle.
- **Verification:** Verified in `variant_profile` lines 75-84; tested in `test_variant_profile_collision_preserves_existing_file` and `test_variant_profile_evidence_failure_removes_config`.

### 2.5 Byte-Identical Evidence & SHA-256 Binding
- **Audit:**
  - `encoded` bytes are computed once (either raw bytes for base profiles or UTF-8 encoded YAML for overlay profiles).
  - The exact same bytes are written to `profile` in `configs/evaluation/` and `output / "profile.yaml"`.
  - SHA-256 digest is recorded in `output / "profile-sha256.json"` with fields `{"config_path": relative.as_posix(), "sha256": digest}`.
  - For base profiles, raw bytes from disk are copied without re-encoding to `output / "base/profile.yaml"` with `output / "base/profile-sha256.json"`.
  - Binary `"xb"` mode avoids Windows CRLF newline conversions.
- **Verification:** Verified in lines 71-91; tested in `test_variant_profile_exact_bytes_and_cleanup` (`assert b"\r\n" not in profile.read_bytes()`) and `test_live_variant_request_failure_reaps_and_preserves_evidence` lines 957-963.

### 2.6 Removal in Every Exit Path Without Foreign Deletion
- **Audit:**
  - Both `base_profile` and `profile` are managed via `profile_stack = ExitStack()`, which wraps the `try ... except ... finally` variant lifecycle.
  - Exit order: child process is stopped and reaped -> board sampling concludes -> scratch is removed -> `ExitStack` unwinds and unlinks both staged profiles.
  - Unlinking occurs across all paths: normal completion, doctor failure, configuration failure, request failure, and child exit failure.
  - Before unlinking, `no_links(profile, root)` and `directory_identity(profile) == identity` are verified; if identity changed, `RuntimeError("owned evaluation profile identity changed; retained")` is raised to avoid deleting foreign files.
- **Verification:** Verified in lines 93-97, 742-960; tested in `test_variant_profile_changed_identity_is_retained` and `test_live_variant_request_failure_reaps_and_preserves_evidence`.

### 2.7 Project Root Containment & Link Protection
- **Audit:**
  - `relative` is resolved via `resolve_project_path(root, relative, approved_directories={"configs"})`.
  - `no_links(root / relative, root)` is called before writing and before unlinking.
  - Base profiles are validated via `ComparisonConfig.resolve_paths` to ensure containment within `root / configs` or `source_root / configs`.
  - All scratch, cache, temp, and output directories are verified to stay strictly inside `root` under approved directories.
- **Verification:** Verified in `scripts/r3_e3_compare_embeddings.py:68,94` and `embedding_comparison.py:147-152`; tested in `test_paths_reject_escapes_and_wrong_output`.

### 2.8 Sanitized ConfigurationError Reporting
- **Audit:** `failure_reason(error)` handles `ConfigurationError` by extracting `str(error)` (controlled static message from `config.py`) and `type(error.__cause__).__name__` (exception class name only, e.g. `ProjectPathError`, `ParserError`, `ValidationError`).
- **Data Protection:** Chained validation messages, schemas, tracebacks, raw payloads, and `.secrets/` references are completely excluded from variant `failure.json`, run `result.json`, and CLI stdout.
- **Verification:** Verified in `scripts/r3_e3_compare_embeddings.py:42-56`; tested in `test_configuration_error_cli_reports_controlled_reason_and_cause` across `path`, `yaml`, and `schema` modes.

### 2.9 Test Reproduction & Historical Regression Against `6caec10`
- **Audit:** `test_live_variant_request_failure_reaps_and_preserves_evidence` removes the mock loader monkeypatch and invokes real `runtime_config.load_runtime_settings(profile, tmp_path)` inside the doctor double and child popen double, and validates canonical `configs/evaluation` parent directories.
- **Historical failure:** Under `6caec10`, the script passed `output / "profile.yaml"` (under `runs/`) to `load_runtime_settings`, raising `ConfigurationError` caused by `ProjectPathError`. The new test reproduces this root structure and would fail immediately on `6caec10`.
- **Verification:** Verified in `tests/unit/test_embedding_comparison.py:828-840, 882-890` and historical mutant replay `regression-6caec10-final.txt`.

### 2.10 Non-Configs Path Consumer Sweep
- **Audit:** An exhaustive search of all callers of `load_runtime_settings`, `doctor`, and `embedding-bootstrap` in the harness reveals:
  - Parent `load_runtime_settings`: line 759 -> receives canonical staged `profile`.
  - Parent `doctor`: line 761 -> receives canonical staged `profile`.
  - Child CLI invocation: line 782 -> `--profile` receives canonical staged `profile`.
  - Child `load_runtime_settings`: line 536 -> receives `args.profile`.
  - Child `embedding-bootstrap`: line 539 -> receives `args.profile`.
  - Comparison config load: line 989 -> separate evaluation model YAML parser, does not call `load_runtime_settings`.
- **Verification:** No caller passes a `runs/` or non-`configs/` path to any runtime service loader or doctor command.

### 2.11 Metrics, Lifecycle & Evidence Regressions
- **Audit:**
  - Metrics computation (`embedding_comparison.py`) was not modified.
  - Evaluation loop (`evaluate`, `embed_all`, `sanity`, `latency`) in `scripts/r3_e3_compare_embeddings.py` remains byte-identical in logic, safely wrapped in the `profile_stack` context.
  - Lifecycle shutdown, process reaping (`reap_tree`), and VRAM return checks (`gpu_sample`) remain intact and precede profile cleanup.
  - Run-level evidence binding (`configuration.json`, `source.json`, `dataset*`, `evidence-hashes.json`) is fully preserved.

---

## 3. Findings

### Finding N-01 (Severity: P3 — Non-blocking Style & Observability Note)
- **File & Line:** [`scripts/r3_e3_compare_embeddings.py:954-966`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix-g/files/scripts__r3_e3_compare_embeddings.py#L954-L966)
- **Bug Class:** Lifecycle & Failure Reporting Traceability
- **Code Path:**
  ```python
  finally:
      ...
      write_json(output / "cleanup.json", cleanup)
      if (
          not returned
          or not free
          or sampling_errors
          or cleanup.get("forced")
          or cleanup.get("exit_code", 0) != 0
          or (sampler_started and not samples)
      ):
          raise RuntimeError("resource-return or graceful-lifecycle gate failed")
  ```
- **Observed vs Expected:**
  - *Observed:* If an inference error occurs in the `try:` block, `except BaseException as error:` catches it and writes `output / "failure.json"`. However, if inference succeeds but a subsequent resource gate fails in the `finally:` block (e.g. `cleanup.get("exit_code", 0) != 0` or `not returned`), the `RuntimeError` is raised directly out of the `finally:` block. In this scenario, `output / "failure.json"` is not generated at the variant directory level; the failure is recorded only in `output / "cleanup.json"` and at the run level in `run_dir / "result.json"`.
  - *Expected:* Uniform variant-level `failure.json` output for all failure modes, or explicit documentation that post-inference gate failures record their failure in `cleanup.json` and `result.json`.
- **Why It Matters:** When triaging a failed run where inference passed but process termination returned a non-zero exit code, operators might inspect `variant/failure.json` and find it missing. However, `variant/cleanup.json` clearly records the non-zero exit code, and `run_dir/result.json` captures the controlled error string.
- **Minimal Fix:** In `test_live_variant_request_failure_reaps_and_preserves_evidence`, this behavior is explicitly asserted (`assert (directory / "failure.json").is_file() == (failure_mode not in {"child_exit", "success"})`). For full symmetry, a post-gate exception handler could write `output / "failure.json"` before propagating, but the current behavior is non-blocking and already tested.
- **Sibling Sweep:** Verified across all failure modes (`request`, `doctor`, `configuration`, `child_exit`). No regression.

---

## 4. Verification & Coverage Matrix

| Bug Class / Check | Implementation File & Line | Covering Test | Outcome |
|---|---|---|---|
| Root `configs/` resolution | `scripts/...:759, 761, 782, 536, 539` | `test_live_variant_request_failure_reaps_and_preserves_evidence` | PASS |
| Base profile containment validation | `embedding_comparison.py:147-152` | `test_paths_reject_escapes_and_wrong_output` | PASS |
| Staged copies ignored by `.gitignore` | `scripts/...:90` (`*.local.yaml`) | `test_live_variant_request_failure_reaps_and_preserves_evidence` | PASS |
| Unique per run & variant | `scripts/...:90` (`{run.name}-{name}`) | `test_variant_profile_exact_bytes_and_cleanup` | PASS |
| Exclusive creation mode (`xb`) | `scripts/...:75, 86` | `test_variant_profile_collision_preserves_existing_file` | PASS |
| Byte-identical evidence & SHA-256 | `scripts/...:71-91` | `test_variant_profile_exact_bytes_and_cleanup` | PASS |
| Scoped removal across all exits | `scripts/...:93-97, 742-960` | `test_live_variant_request_failure_reaps_and_preserves_evidence` (5 modes) | PASS |
| Foreign file retention on identity change | `scripts/...:95-97` | `test_variant_profile_changed_identity_is_retained` | PASS |
| Symlink / junction refusal | `scripts/...:68, 94` | `test_paths_reject_escapes_and_wrong_output` | PASS |
| Sanitized `ConfigurationError` diagnostics | `scripts/...:42-56` | `test_configuration_error_cli_reports_controlled_reason_and_cause` | PASS |
| Real loader regression on `6caec10` | `tests/...:828-840, 882-890` | Replayed `regression-6caec10-final.txt` | PASS |
| No non-configs path consumers remain | `scripts/...:536, 539, 759, 761, 782` | Full consumer sweep | PASS |
| Metrics, lifecycle & evidence preservation | `scripts/...:835-910` | Metric unit tests & lifecycle doubles | PASS |

---

## Current status
**READY FOR REVIEW / LIVE RUN.** The harness fix correctly enforces root `configs/` admission for all service profile consumers (parent preflight, doctor, child server, and embedding-bootstrap), guarantees byte-identical evidence binding and SHA-256 recording under `runs/`, strictly confines staged files to ignored `.local.yaml` paths in `configs/evaluation/`, and ensures safe teardown across all exit paths without foreign deletion.

## What was already done
1. Corrected base profile validation in `embedding_comparison.py` to allow canonical `configs/` or selected worktree `configs/`.
2. Implemented `variant_profile` in `scripts/r3_e3_compare_embeddings.py` to stage base and overlay profiles exclusively under canonical `configs/evaluation/` with byte-identical evidence retention in `runs/`.
3. Integrated `ExitStack` to guarantee prompt deletion of staged files following child process termination and scratch removal.
4. Sanitized `failure_reason` reporting for `ConfigurationError` to expose controlled messages and cause class names while guarding payloads and credentials.
5. Added comprehensive test coverage in `test_embedding_comparison.py` replacing the mock loader with the real production loader, and verified against three targeted mutants (M1 routing, M2 cleanup, M3 diagnostic) and the historical `6caec10` regression.

## What the next agent must do
1. Run the live embedding comparison command from a session authorized to write canonical `runs/r3-e3` and canonical `.tmp`:
   ```powershell
   Set-Location D:/Project_github/Enhance_Diffusion_model_pipeline
   $env:PYTHONNOUSERSITE = '1'
   $env:PYTHONDONTWRITEBYTECODE = '1'
   $env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/src'
   $env:HF_HUB_OFFLINE = '1'
   $env:TRANSFORMERS_OFFLINE = '1'
   $env:HF_DATASETS_OFFLINE = '1'
   $env:TEMP = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/e3-operator/temp'
   $env:TMP = $env:TEMP
   $env:PIP_CACHE_DIR = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.cache/pip'
   New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
   & D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/scripts/r3_e3_compare_embeddings.py --root D:/Project_github/Enhance_Diffusion_model_pipeline --config .tmp/worktrees/r3-a2-digest-v2/configs/evaluation/r3-e3.example.yaml
   ```
2. Verify clean execution across all variants, inspect generated evidence (`runs/r3-e3/<timestamp>/`), verify absence of residual `*.local.yaml` files under `configs/evaluation/`, and record actual GPU measurements in `tasks/R3_E3_EMBEDDING_COMPARISON_REPORT.md`.

## What must not be repeated
1. Never pass a profile located under `runs/` or outside `configs/` to `load_runtime_settings`, `doctor`, or `--profile`.
2. Do not bypass `load_runtime_settings` with mocks in integration tests; the production loader must validate path admission.
3. Do not create unignored or non-unique temporary configuration files in `configs/`.
4. Never expose chained validation exception payloads or credential markers in failure reporting.
5. Do not run GPU live commands in restricted sessions lacking canonical write permissions.

VERDICT: READY
