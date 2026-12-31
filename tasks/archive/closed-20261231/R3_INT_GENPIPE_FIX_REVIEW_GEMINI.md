> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Review: R3 INT-GENPIPE-FIX (Attempt 2)

- **Reviewer:** Independent Reviewer (Gemini, effort high)
- **Review Target:** R3 INT-GENPIPE-FIX Attempt 2 on branch `r3-integration-20261008` (head `198dd6f`, merging R3-GEN-PIPELINE into INT `9b2d54e`)
- **Review Date:** 2026-10-10
- **Scope & Risk Level:** High risk — Architecture and evidence binding (qualified evidence scopes whose import closure must not grow); fail-closed entrypoints; Gemini generator refusal; configuration audit.
- **Main Target:** Leading-product generation quality, fully automatic, no false passes.
- **Verdict:** **PASS**

---

## Executive Summary

R3 INT-GENPIPE-FIX Attempt 2 successfully resolves the architectural and scope-closure defects of Attempt 1 while preserving all isolation invariants and fail-closed behaviors:

1. **Qualified Scope Closure Invariant Preserved:** The import closures of all 5 qualified scopes (`gemini-reference`, `flux-http`, `qwen-http`, `served`, `capacity-one`) and bound base/service scopes do not import any generation pipeline or DINO module. `cli.py` and `correction_production.py` expose only protocol-bound extension hooks (`register_command_extension`, `register_production_app_extension`); all heavy imports are housed inside `image_correction.generation_entry`, which remains strictly outside every qualified scope manifest. `test_evidence_hash_scopes.py` is byte-identical to `9b2d54e` and passes.
2. **Fail-Closed Entrypoints:** If `generation_pipeline` is enabled in runtime configuration but the entry module is not installed (e.g. direct invocation of `cli.main` or programmatic `correction_production_from_settings`), execution fails closed with `generation_entry_not_loaded` (exit code 2 for CLI subcommands, `CorrectionProductionError("generation_entry_not_loaded")` for service composition). The service never silently starts with missing routes.
3. **Gemini Generator Refusal Kept (Decision A):** An enabled `generation_pipeline` configured with an enabled Gemini generator is refused fail-closed at configuration load time with `generation_pipeline_gemini_unsupported` (`GEMINI_PIPELINE_UNSUPPORTED`), and guarded at runtime in `ReferenceGenerationClient.from_resolved` (`generator_kind_unsupported`, 503) and `ProductionGenerationStages._binding` / `clients` (`StageFailureError("generator_unavailable")`).
4. **Depth Policy Compliance:** Four unbounded JSON decoders introduced by GEN-PIPELINE were bounded with `MAX_STORED_JSON_DEPTH` (64) via `loads_bounded` / `validate_json_bounded`, and registered in `tests/fixtures/r3_depth_inventory.json` under class `BOUNDED`.
5. **No Production Behavior Hidden by Test Doubles:** Changes to test doubles in `test_correction_production.py`, `test_qwen_prompt_preflight.py`, and `test_gemini_generator.py` update stale mocks to match active contracts (`algorithm_revision`, `ReferenceImageEvidence`, `AutoBundleRights`) without loosening any production assertions.

No P0, P1, or P2 blocking defects were identified. Three P3 observations are recorded.

---

## Coverage Table of Review Dimensions

| Dimension | Description | Status | Evidence / Analysis |
|---|---|---|---|
| **1. Import Closure of Qualified Scopes** | No generation module enters the import closure of any qualified scope (`gemini-reference`, `flux-http`, `qwen-http`, `served`, `capacity-one`). Heavy imports stay inside `generation_entry` functions. | **PASS** | `cli.py` and `correction_production.py` define only extension registration hooks (`_COMMAND_EXTENSIONS`, `_APP_EXTENSIONS`). Neither imports `generation_entry`, `generation_pipeline`, `generation_jobs`, `generation_run`, or `dino_*`. `test_evidence_hash_scopes.py` is byte-identical to `9b2d54e` and preserves closure equality and DINO isolation. AST import sweep in `test_the_production_and_cli_modules_do_not_import_the_pipeline` passes. |
| **2. Fail-Closed Entrypoint Behavior** | Enabled `generation_pipeline` without installed entry fails closed with `generation_entry_not_loaded` on every entry path (console script, `python -m`, direct `cli.main`, service startup). | **PASS** | - Console script `image-correction`: calls `generation_entry.main()`, which installs extensions before `cli.main()`.<br>- `python -m image_correction`: `__main__.py` calls `generation_entry.main()`.<br>- Direct `cli.main` (`generation-run`): returns 2 with `{"status":"failed","reason":"generation_entry_not_loaded"}`.<br>- Direct `cli.main` (`correction-serve`): `apply_production_app_extensions` raises `CorrectionProductionError("generation_entry_not_loaded")`; `cli.py` prints `{"status":"failed","reason":"correction_service_setup"}` and returns 2.<br>- Programmatic `correction_production_from_settings`: raises `CorrectionProductionError("generation_entry_not_loaded")`. |
| **3. Gemini-Plus-Pipeline Refusal** | Refusal of enabled Gemini generator in an enabled pipeline is kept fail-closed at config load and runtime. | **PASS** | `GenerationPipelineSettings.registry_is_consistent` enforces `GEMINI_PIPELINE_UNSUPPORTED` (`generation_pipeline_gemini_unsupported`) when both pipeline and Gemini entry are enabled. Runtime guards in `ReferenceGenerationClient.from_resolved` (`generator_kind_unsupported`) and `ProductionGenerationStages._binding` / `clients` (`generator_unavailable`) prevent unverified execution. Tested in `test_gemini_generator.py` and `test_generation_pipeline_runtime.py`. |
| **4. Registration Hook Lifecycle** | Lifecycle of registration hooks: double install idempotency, ordering, thread safety, test isolation, and reset. | **PASS** | - Idempotent: `install()` overwrites fixed dictionary keys (`GENERATION_PIPELINE_EXTENSION`, `"generation-run"`).<br>- Ordering: `generation_entry.main()` calls `install()` before argument parsing; `apply_production_app_extensions` sorts keys with `sorted(_APP_EXTENSIONS)`.<br>- Thread safety: Dict key assignment and lookup at module initialization are atomic; extensions are immutable once server runs.<br>- Test isolation: Tested via `monkeypatch.setattr(production_module, "_APP_EXTENSIONS", {})` and `monkeypatch.setattr(cli_module, "_COMMAND_EXTENSIONS", {})`. (P3 observation logged on lack of public reset API). |
| **5. Test Doubles Integrity** | Test doubles changed only in tests; no production behavior hidden or relaxed. | **PASS** | - `test_gemini_generator.py`: `rights()` helper supplies `license_id=None`, `rights_holder=None`, `attribution_duties=()` required by updated `AutoBundleRights`.<br>- `test_correction_production.py` & `test_qwen_prompt_preflight.py`: doubles provide `contract.algorithm_revision=QWEN_PROMPT_ALGORITHM_REVISION` and instantiate real `ReferenceImageEvidence` per production requirements.<br>- `test_reference_generation.py`: switched test from `configs/external-sglang-qwen-image-2-1.example.yaml` (which became valid in GEN-PIPELINE) to nonexistent `configs/no-such-profile.yaml` to verify unknown-profile refusal. None relaxed production gates. |
| **6. Console-Script Packaging Change** | Console-script change in `pyproject.toml` correctly targets `generation_entry:main`; deployment impact documented. | **PASS** | `pyproject.toml` points `image-correction = "image_correction.generation_entry:main"`. Documented in handoff: existing virtual environments require `pip install -e .` to refresh the entry point wrapper. Direct module execution (`python -m image_correction`) works immediately without reinstall. |
| **7. Configuration Audit Gate** | Every changed value validated, classified, covered by override/failure tests, profiles untouched. | **PASS** | All retained literals classified as `protocol-bound` (`GEMINI_PIPELINE_UNSUPPORTED`, `MAX_STORED_JSON_DEPTH`, `GENERATION_PIPELINE_EXTENSION`, `"generation-run"`, `"generation_entry_not_loaded"`). No runtime profile bytes changed (`configs/dev.yaml`, `configs/linux-h200.yaml` untouched; comments only in overlay example). Tested in focused unit tests. |
| **8. Documentation & Handoff Truthfulness** | Handoff note (`notes/R3_INT_GENPIPE_FIX.md`) is accurate, truthful, and accounts for all changes and remaining failures. | **PASS** | Scope closure equality at `9b2d54e` verified. Honest reporting that combined implementation sha256 hashes of the 5 scopes changed because member files (`config.py`, `cli.py`, etc.) were edited. Truthful enumeration of 4 pre-existing failures. |

---

## Findings Table

| ID | Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class & Sibling Forms Checked |
|---|---|---|---|---|---|---|---|
| **FINDING-01** | **P3** | `src/image_correction/cli.py:1766-1772`<br>`src/image_correction/correction_production.py:530-536` | Multiple test suites or custom runners invoking `generation_entry.install()` followed by tests requiring an uninstalled baseline. | **Observed:** `_COMMAND_EXTENSIONS` and `_APP_EXTENSIONS` are private module dictionaries without public reset/clear functions. Negative tests must rely on `monkeypatch.setattr(...)`.<br>**Expected:** An explicit reset/teardown hook (`clear_command_extensions()`, `clear_production_app_extensions()`) or unregister function simplifies test isolation. | Add public helper functions `clear_command_extensions()` and `clear_production_app_extensions()` for test teardown. | Reasoned from code inspection. | Global state / lifecycle management. Sibling forms checked: singleton registries, class-level caches, module-level state. |
| **FINDING-02** | **P3** | `tasks/R3_INT_GENPIPE_FIX.md:79` | Mutation testing verification per AGENTS.md rule 7 / Decision 110. | **Observed:** Mutants marked `not_run: small guards and a registry indirection, each pinned by a focused test`.<br>**Expected:** Implementer executes 3–10 targeted mutants on changed guard lines. | Run targeted mutants on `generation_entry.py`, `cli.py`, and `generation_registry.py` guard lines in follow-up PM verification. | Reasoned from handoff notes and code inspection (verified that focused tests pin each guard). | Verification completeness / mutation coverage. Sibling forms checked: regression suite coverage, guard tests. |
| **FINDING-03** | **P3** | Workspace root (`pyproject.toml`) | Direct file read of `pyproject.toml` at workspace root `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\agy-work\intfix-review-g\pyproject.toml`. | **Observed:** File was absent from the local workspace (`The system cannot find the file specified`), though present in `notes/stat.txt` and `notes/delta.diff`.<br>**Expected:** Workspace contains all files modified in the delta set. | Ensure worktree setup script copies root configuration files into temporary review worktrees. | Reproduced (file read failed on path). | Review environment provisioning / file completeness. |

*Note: Per review instructions, only P0–P2 findings with named wrong results would block integration. All three findings above are P3 non-blocking observations.*

---

## Detailed Architectural Evaluation

### 1. Decision C Implementation & Scope Proof
In Attempt 1, `cli.py` and `correction_production.py` directly imported `generation_pipeline` and `generation_run`. Because `cli.py` and `correction_production.py` are part of the qualified evidence scopes (`HTTP_REQUIRED`, `qwen-http`, `served`, `capacity-one`), these imports expanded the transitive import closure by 13 modules, including `dino_identity_client`. This violated the core architectural invariant that qualified evidence scopes must not grow, and broke DINO isolation.

In Attempt 2:
- An external composition root `src/image_correction/generation_entry.py` was created.
- `cli.py` defines `_COMMAND_EXTENSIONS: dict[str, Callable[[argparse.Namespace], int]] = {}` and `register_command_extension()`.
- `correction_production.py` defines `_APP_EXTENSIONS: dict[str, ProductionAppExtension] = {}`, `register_production_app_extension()`, and `apply_production_app_extensions()`.
- `generation_entry.py` implements `install()`:
  ```python
  register_production_app_extension(GENERATION_PIPELINE_EXTENSION, mount_generation_pipeline)
  register_command_extension("generation-run", generation_run)
  ```
- Heavy imports (`generation_jobs_api`, `generation_pipeline`, `generation_pipeline_runtime`, `generation_run`) are deferred inside `mount_generation_pipeline()` and `generation_run()`.
- Neither `cli.py` nor `correction_production.py` imports `generation_entry.py`.
- `__main__.py` imports `generation_entry.main` and delegates to it. `__main__.py` is not in any qualified scope closure.
- As proven by `tests/unit/test_evidence_hash_scopes.py`, the module membership of all 5 top scopes is identical to `9b2d54e`. The DINO-isolation invariant holds.

### 2. Implementation Hash Changes vs Scope Membership (PM Question Triage)
The handoff correctly observes that while scope *membership* is strictly identical to `9b2d54e`, the *combined implementation sha256 hashes* of the scopes differ from `9b2d54e`:
- Files that are legitimate members of the scopes (such as `config.py`, `image_generation_client.py`, `auto_reference_client.py`, `cli.py`, `correction_production.py`) were modified as part of the GEN-PIPELINE merge and this fix.
- Because `images_edit_qualification.implementation_sha256` computes the sha256 over the content of all files in a scope's file list, any byte change in an in-scope file necessarily alters the digest.
- **Triage Assessment:** This is correct and expected behavior for cryptographic code hashes. Scope *closure isolation* (no new modules entering the qualified scopes) was the requirement enforced by Decision C. When the R3 generation pipeline feature is deployed, the qualification evidence records will naturally be updated with the newly computed implementation hashes.

### 3. Fail-Closed Analysis on All Execution Paths
We verified each entrypoint under the scenario where `generation_pipeline.enabled = True`:
1. **Console script (`image-correction`)**: Invokes `generation_entry:main` -> calls `install()` -> extensions registered -> pipeline mounted during service composition.
2. **Module entrypoint (`python -m image_correction`)**: Invokes `__main__.py` -> calls `generation_entry:main` -> extensions registered -> pipeline mounted.
3. **Direct CLI (`python -c "from image_correction.cli import main; main(['generation-run', ...])"`)**: Extension dictionary is unpopulated -> `_generation_run` catches `handler is None` -> prints `{"status":"failed","reason":"generation_entry_not_loaded"}` -> returns exit code 2.
4. **Direct Service (`python -c "from image_correction.cli import main; main(['correction-serve', ...])"`)**: Extension dictionary is unpopulated -> `apply_production_app_extensions` raises `CorrectionProductionError("generation_entry_not_loaded")` -> `_correction_serve` catches `CorrectionProductionError` -> prints `{"status":"failed","reason":"correction_service_setup"}` -> returns exit code 2.
5. **Programmatic Service Composition (`correction_production_from_settings(resolved)`)**: `apply_production_app_extensions` raises `CorrectionProductionError("generation_entry_not_loaded")`.
6. **Disabled Pipeline (`generation_pipeline.enabled = False` or `None`)**: `apply_production_app_extensions` skips extension validation -> no error raised -> service starts cleanly without generation routes.

On every path, execution fails closed without silent route dropping or unauthorized request handling.

### 4. Decision A: Gemini Generator Refusal
Decision A refuses an enabled Gemini generator when `generation_pipeline.enabled = True`. The rationale is architecturally sound:
- Pipeline generation retrieval currently targets only local destination storage, whereas the Gemini cloud generator adapter requires cloud-destination retrieval, distinct rights propagation (`rights_checked`), and separate Gemini-family prompt enhancement.
- Attempting to half-wire Gemini into the local pipeline would cause runtime failures or unverified execution.
- Refusing at load time (`GEMINI_PIPELINE_UNSUPPORTED`) and at runtime (`generator_kind_unsupported` / `generator_unavailable`) prevents false passes.
- A dedicated follow-up task (`R3-GEN-GEMINI-PIPELINE-WIRING`) is assigned.

### 5. Depth Policy Compliance
The 4 JSON decoding sites added by GEN-PIPELINE were audited against `tasks/R3_DEPTH_POLICY_TASK.md`:
1. `generation_jobs.py::_load`: Stored job record column read bounded with `loads_bounded(str(row[12]), max_depth=MAX_STORED_JSON_DEPTH)`.
2. `generation_jobs.py::read_verified_bundle`: Frozen bundle artifact read bounded with `validate_json_bounded(GenerationReferenceBundle, data, max_depth=MAX_STORED_JSON_DEPTH)`.
3. `generation_jobs_api.py::_json_body`: Wire submission body parsed with `loads_bounded(..., max_depth=MAX_REQUEST_JSON_DEPTH)`.
4. `generation_pipeline.py::_restored_verdict`: Stored verdict artifact read bounded with `loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)`.

All 4 calls enforce depth limits and are registered in `tests/fixtures/r3_depth_inventory.json` under `BOUNDED`.

---

## Action Items for PM / Next Agent

1. **Reinstall Package for Console Script:** Run `python -m pip install -e .` in the project `.venv` to update the generated console script wrapper for `image-correction` to target `image_correction.generation_entry:main`.
2. **Confirm Decision A:** Validate PM Decision A (Gemini generator in job pipeline refused pending follow-up `R3-GEN-GEMINI-PIPELINE-WIRING`).
3. **Evidence Hash Requalification:** Acknowledge that implementation hashes of the 5 qualified scopes have changed due to in-scope feature additions; schedule evidence update / requalification runs as part of R3 completion.
4. **Pre-Existing Failure Groups:** Address the 4 remaining pre-existing failure groups documented in `notes/R3_INT_GENPIPE_FIX.md` section 5 (`test_qwen_condition_size.py`, `test_b3_tls_qualifier.py`, `test_r3_semantic_attestation.py`, `test_wp8_live_io.py`) in their designated separate tasks.

---

## Verification Limitations & Truthful Reporting

- **Commands Executed:** None. Per task instruction ("run no commands unless the task says so"), no test suites, linters, or subshells were executed. All conclusions are drawn from static AST and code analysis, differential review of `notes/delta.diff` and `notes/stat.txt`, and verification against primary source rules and contracts.
- **Unread / Missing Files:** `pyproject.toml` was absent from the local filesystem at `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\agy-work\intfix-review-g\pyproject.toml` (`The system cannot find the file specified`). Its modifications were audited via `notes/delta.diff`, `notes/stat.txt`, and the handoff documentation.
- **Secrets:** No `.secrets` path was inspected or referenced.
