> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-SCOPES: fix CI run 38740003507 (evidence scope manifests)

- **State:** implemented in worktree `r3-ci-scopes` (base `ec4b3285`); PM commits. No Git writes by the implementer.
- **Requirements:** R-261 (evidence binding); decision 259 (CI loops until green).

## Step 0

- **Unknowns:** whether the OCR modules are reached accidentally; whether R3-REQUEST-V2 adds more.
- **Plan:** name each import chain, add the legitimate modules to the manifests, run the whole scope test on the head.
- **Finish line:** `test_evidence_hash_scopes.py` is green and the effect on bound evidence is recorded.

## Report

**Cause.** One chain for all five scopes (the shortest path from each scope root; the same on every root):

| Missing module | Chain from every scope root |
| --- | --- |
| `ocr_settings.py` | root -> `config.py` -> `ocr_settings` (function-level import at `config.py:10370`, `check_resolved_venv`) |
| `ocr_identity.py` | root -> `config.py` -> `ocr_settings` -> `ocr_identity` (module-level) |
| `ocr_worker_wire.py` | root -> `config.py:92` (`MAX_FRAME_BYTES`, used as a validator bound at `config.py:5180`) |
| `resource_settings.py` | root -> `config.py:113` (`ResourceSettings`, field type at `config.py:5163`); also via `ocr_settings` |

The roots are `gemini_reference_smoke`, `flux2_private_http`, `qwen21_qualification`, `images_edit_qualification` (served) and `images_edit_capacity_one_qualification`.

**The imports are legitimate, not accidental.**
- `config.py` is in every scope.
- It uses the four modules for the profile schema and its validation (field type, wire bound, venv check).
- The modules are stdlib plus pydantic only; none is a heavy OCR module.
- A change to any of them changes what a profile accepts, so it must stale evidence. No smaller fix is proposed and no runtime behaviour changes.

**Fix.**
- Four lines plus one comment added after `process_origin.py` in each of:
  - `gemini_reference_smoke.py` `IMPLEMENTATION_FILES`
  - `flux2_private_http.py` `IMPLEMENTATION_FILES`
  - `qwen21_qualification.py` `HTTP_IMPLEMENTATION_FILES`
  - `images_edit_served_evidence.py` `MICRO_BATCH_IMPLEMENTATION_FILES`
- `CAPACITY_ONE_IMPLEMENTATION_FILES` spreads the micro-batch tuple, so it is covered.
- Base and service scopes (`BASE_`/`SERVICE_IMPLEMENTATION_FILES`, FLUX and SDXL bases) are unchanged: their own tests pass.
- New pinning test `test_top_scopes_hash_the_ocr_reader_and_resource_settings_modules` (`OCR_READER_MODULES`, parametrized over the five scopes), beside the count-route one of commit `90d3bd04`.

**R3-REQUEST-V2.** The head already contains `b35a3fef`. The whole `test_evidence_hash_scopes.py` fails only on these four modules before the fix; it adds no other missing module.

**Effect on bound evidence (recorded, not rebound).**
- `implementation_sha256` hashes every file name and its bytes in order (`images_edit_served_evidence.py:725-729`). Adding four names therefore changes the hash of all five top scopes: gemini-reference, flux-http, qwen-http, served, capacity-one.
- Base and service hashes do not change from this edit.
- Scope hashes are bound by qualification reports under `runs/` (untracked), referenced from profiles through `*_evidence_path`, for example `runs/r3-gpu/20261012-132720/flux-http/flux2-http-qualification.json` (`implementation_sha256` `03b6b991...`) and `runs/r3-gpu/20261011-200332/qwen-http/...`.
- Those reports already compared unequal against the batch head before this change: `config.py` itself changed in the R3-OCR-READERS merges, and `config.py` is inside every scope. This fix does not newly stale them. A rebind (`scripts/r3_e2e/rebind_evidence.py`) or a re-run is a PM or GPU-round step.
- Committed `tasks/*_EVIDENCE.json` (`R3_A3_A5`, `R3_A3_A6A`, `R3_A3_REVIEW_A4_SOL`) hold mutation and review output, not scope hashes: nothing in them reads as stale.
- `tasks/reports/r3-integration/source-hash-scopes.json` is a historical R2 integration record; it is not a gate.

## Checks

- `test_evidence_hash_scopes.py` alone: 93 passed (final bytes, `-n 2`, through the limiter).
- Scope-pinning batch (15 files): 962 passed, 14 skipped.
  - Files: flux2_private_http, gemini_reference_smoke, images_edit_capacity_one/qualification/served_evidence, qwen21_qualification, flux2_global_edit_qualification, flux2_service_concurrency_smoke, editor_concurrency_smoke, editor_smoke, flux2_smoke, r3_precision_a2_fix1, wp10_requalification_script, language_tables.
  - The skips are platform or venv skips (procfs, symlinks, canonical-venv child, missing diagnostic runs).
  - The batch ran before the final one-line SIM300 rewrite of the new test; that file was rerun alone (93 passed).
- `ruff format --check`: `5 files already formatted`. `ruff check`: `All checks passed!` (after fixing SIM300 in the new test). `flake8`: clean. `mypy` (5 files, once): `Success: no issues found in 5 source files`.
- Mutants on a scratch copy (focused tests; all killed):
  1. Drop `ocr_settings.py` from `MICRO_BATCH_IMPLEMENTATION_FILES`: 4 failures (served and capacity-one, in the pin test and the closure test).
  2. Add stray `sam_count_sweep.py` to the flux-http manifest: closure test fails with `extra: ['sam_count_sweep.py']`.
  3. Drop `resource_settings.py` from gemini-reference: 2 failures (pin and closure).

## Configuration impact

None. The change only extends hash-scope file lists (an integrity manifest) and a test. No service or backend, no model, device, path, limit or default is added or changed, and no literal is introduced; the string literals added are artifact-bound module names.

## not_run

- Full suite, Ubuntu CI and Windows CI (the push CI is canonical).
- Evidence rebinding, `verify_evidence_bindings.py` and `check_evidence_composition.py` against `runs/` (PM or GPU-round step).
- GPU, model, provider and network runs: none needed.
