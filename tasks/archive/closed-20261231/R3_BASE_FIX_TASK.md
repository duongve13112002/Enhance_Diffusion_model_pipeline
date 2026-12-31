> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-BASE-FIX task (attempt 2, Sonnet 5.5 effort medium)

Branch `r3-base-fix-20261010`; attempt 1 = `ba851ef` (Gemini, PM-corrected); attempt 2 = staged, uncommitted. Base INT `12e6ecf`.

## Research evidence

| Source | Raw/summary | Finding | Class |
|---|---|---|---|
| `src/image_correction/config.py:4894-4900` (`PolicySettings` before-validator) | raw | `preservation_mode` AND `allow_global_edit` are required explicitly; `preservation_mode` is `Literal["pixel_exact","semantic"]` | code inspection |
| `config.py:7311` `project_service_secret_loader` | raw | Typed-context and test-mode revalidation gate; raises `ConfigurationError("service credential context ...")` | code inspection |
| `vlm_selection.py:253` `role_settings` | raw | Reads `resolved.vlm_source_config_json` and re-validates settings before any gate (R3-VLM-SELECT `3f507a5`) | code inspection |
| `.tmp/agy-work/base-failures-g/out/triage.md` | summary | Classes C1-C5, written without running tests; attempt 1 mis-stated two root causes (C2, C5 test) | agent finding, re-verified |
| pytest runs below | raw | Failures reproduced before the fix, green after | experiment |

## Classes

| Class | Verified root cause | Code or test | Fix (file:line) | Tests | Sibling sweep |
|---|---|---|---|---|---|
| C1 (17) | Tests assumed a project-root `.venv`; a worktree has none, so `ProjectPaths` raised `ProjectPathError` (doctor crashed with a traceback) | Test environment assumption plus a small code gap (doctor) | `cli.py:569` doctor also catches `ProjectPathError` and returns the same clean `failed`/2; `test_editor_process.py:136` and `test_flux2_private_http.py:2045` skip when `.venv` is absent; `test_cli.py` uses a synthetic root | `test_cli.py` (positive plus new missing-venv test), `test_editor_process.py` | Skips are conditional on `.venv` absence, so they run in the canonical checkout and CI. `not_run` here: 15 `FixtureProcess` tests plus the flux2 launcher test |
| C2 (1) | Test payload omitted required policy keys. **Attempt 1's `preservation_mode: "strict"` was invalid** (schema allows `pixel_exact`/`semantic`) and `allow_global_edit` was also required | Test | `test_vlm_diagnostic_config.py:181` now `allow_cloud True, allow_global_edit False, preservation_mode "semantic"` | that file passes | Other `policy` payloads in the delta set pass |
| C3 (1) | Managed-local `SimpleNamespace` double lacked `allow_tf32` | Test | `test_wp12_service_boundary.py:526` `allow_tf32=False` | file passes | Same attribute handled in `_external_editor_binding` (C4) |
| C4 (36) | External editor binding fixture omitted `allow_tf32`; the schema stays a strict bool (PM decision: nullable would leak `bool \| None` into precision callers and add a hidden default) | Test helper | `test_loopback_composition_security.py:1572` `allow_tf32=False` | loopback file, 250 passed | `test_r3_precision*.py` pass |
| C5 (30) | Recorded-listener normalisation lived inline in `validate_served_report` and handled only two of three excluded policies; the test `_report` stored the full dump | Code plus test | `config.py:1928` single `EDIT_EVIDENCE_EXCLUDED_POLICIES`; `config.py:2867` `normalize_listener_evidence_projection` (typed or mapping), used by `edit_evidence_projection`, `images_edit_served_evidence.py:812-813`; a non-mapping recorded listener now fails with an explicit `ServedReportError`; `_report` uses `edit_evidence_projection()` | `test_images_edit_served_evidence.py`; attempt 1's new test never ran (it wrote into directories it never created), now `mkdir` | One constant shared by writer and verifier |
| C6 (new, 4 tests) | **Product defect from R3-VLM-SELECT:** `role_settings` used the resolved context before the test-mode credential gate, so a duck-typed context raised `AttributeError` and a settings-replaced one raised an unrelated validation error, instead of `ConfigurationError("credential context")` | **Code** | `vlm_selection.py:253` `role_settings` calls `project_service_secret_loader(resolved)` first in loopback test mode. Every caller (`qwen_client` x5, `requirement_runtime` x2, `prompt_enhancement`, `vlm_selection`) goes through it | `test_a3_*[...qwen_factory]` (4 tests) | Swept all `role_settings(` callers and all `project_service_secret_loader`/`outbound_ca_forbidden_secret_root` users: only `qwen_factory` entered through `role_settings` in the test; the gate at the single entry covers the class |

## Review of attempt 1 changes

- `normalize_listener_evidence_projection`: correct. The typed branch equals the old dump minus the excluded set; the mapping branch filters the same set. The new test shows a changed bound field is refused and changed excluded policies are accepted.
- Doctor `ProjectPathError`: correct and covered by a new test; it was a real traceback path.
- `.venv` skips: conditional on `.venv` existence, so they run where it exists (canonical checkout, CI).
- Defects found in attempt 1: C2 value `"strict"` plus the missing `allow_global_edit`; the new served-evidence test could not run.

## Configuration impact and audit

No configuration change: no setting, schema field, profile or default is added or changed. C5 moves an existing literal set into a named constant. C6 adds a gate, not a setting. `allow_tf32` stays a strict bool.

| Value | Config path | Validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|---|
| `EDIT_EVIDENCE_EXCLUDED_POLICIES` | none (evidence schema) | n/a | n/a | new served-evidence test | protocol-bound |
| test-mode gate in `role_settings` | `loopback_test_security` (existing) | `project_service_secret_loader` | existing | `test_a3_*[qwen_factory]` | safety-bound |
| test values (`semantic`, `False`, `1024`) | none | n/a | n/a | n/a | test-only |

## Checks

- `ruff check src tests`: All checks passed. `ruff format --check src tests`: 633 files already formatted. `mypy src`: Success, no issues found in 233 source files.
- Delta tests (slot limiter, `-n 2`): `test_editor_process`, `test_loopback_composition_security`, `test_images_edit_served_evidence`, `test_cli`, `test_flux2_private_http`, `test_vlm_diagnostic_config`, `test_wp12_service_boundary`, `test_r3_precision`, `test_r3_precision_attacks`, `test_r3_gen_8gb_profile`, `test_vlm_selection`, `test_qwen_client`: **741 passed, 21 skipped**.

## Mutants (copied allowlist tree; all killed)

| # | Change | Result |
|---|---|---|
| 1 | `role_settings` gate condition inverted | 4 failed (qwen_factory a3 tests) |
| 2 | mapping branch no longer filters excluded policies | new served test failed |
| 3 | doctor catches only `ConfigurationError` | `test_cli` failed |
| 4 | `reference_generation` removed from the excluded set | new served test failed |

## not_run

- 15 `FixtureProcess` tests in `test_editor_process.py` and `test_windows_venv_launcher_and_real_child_share_the_owned_job`: skipped in the worktree (no `.venv`); they need the canonical checkout or CI.
- Host-limit skips (symlink privilege, DOS short names, Linux procfs, absent diagnostic runs): not caused by this change.
- Full suite: not run (worktrees never run it).

## Handoff labels

- **Current status:** all 6 residual failures fixed; delta set green.
- **What was already done:** C1-C6 above; scratch removed.
- **What the next agent must do:** the PM commits, then runs the skipped `.venv` tests from the canonical checkout or CI.
- **What must not be repeated:** do not make `allow_tf32` nullable; do not re-run the delta set unchanged.

## Attempt 3 (Sonnet 5.5, effort medium): review `R3_BASE_FIX_REVIEW_CLAUDE.md` F1, N1, N2, N3

| ID | Root cause | Fix (file:line) | Test |
|---|---|---|---|
| F1 (P2) | The `.venv` skip sat in the shared double `FixtureProcess._start`. It fired on a service worker thread (`Skipped` became `ServiceDeadlineError` in `test_prelaunch_failure_reaches_the_service_caller_and_keeps_service_healthy_mock`) and hid 18 mocked tests that need no `.venv` | Skip removed from `_start`. New fixture `requires_project_venv` (`test_editor_process.py`, before `work()`) skips on the test thread only when `project_root/.venv` is absent; applied with `@pytest.mark.usefixtures` to the 14 tests that launch the real interpreter | `test_editor_process.py`, `test_linux_process_ownership.py` |
| N1 (P3) | `PromptEnhancer.from_resolved` caught `ValueError`, and `ConfigurationError` is a `ValueError`, so a tampered test-mode credential context was reported as `enhancer_setup_unsupported` | `prompt_enhancement.py` ~L637: `except ConfigurationError` returns `unavailable("enhancer_credential_context_refused", ...)` ahead of the `ValueError` branch | `test_vlm_selection_a2.py::test_enhancer_separates_a_credential_context_refusal_from_unsupported_setup` (two cases; `role_settings` is a labelled double that raises) |
| N2 (P3) | The doctor interpreter-mismatch branch (`cli.py` ~L567) had no test | New test | `test_cli.py::test_doctor_refuses_an_interpreter_outside_the_project_venv` |

**Sibling sweep (F1 class: skip in a shared helper or off the test thread).** `grep pytest.skip|skipif` in `test_editor_process.py` and `test_flux2_private_http.py`: the remaining a1/a2 skip is `test_flux2_private_http.py:2046`, at the start of a test body on the main thread, and that test launches the real `.venv` python, so it is correct. No other skip was added in a1 or a2 (`git diff 12e6ecf` for `pytest.skip`). The other `FixtureProcess` consumers (`test_linux_process_ownership.py`, 5 import sites) have no skip of their own. Checked by running with the skip removed: exactly the 14 listed failures, the rest pass.

**Skip counts in a worktree** (`test_editor_process.py` + `test_linux_process_ownership.py`):

| | passed | failed | skipped for no `.venv` |
|---|---|---|---|
| before a3 (a2 head) | 405 | 1 (F1) | 32 |
| after a3 | 424 | 0 | 14 (only real-child tests) |

Other skips are host limits (Linux real-process CI; symlink privilege; DOS short names; procfs; absent diagnostic runs).

**Checks:** `ruff check src tests`: All checks passed; `ruff format --check src tests`: 633 files already formatted; `mypy src`: Success, no issues found in 233 source files. Delta tests (slot limiter, `-n 2`): the a2 set plus `test_linux_process_ownership`, `test_vlm_selection_a2`, `test_prompt_enhancement_modes`, `test_requirement_runtime`: **1250 passed, 34 skipped, 0 failed**.

**Mutants (copied allowlist tree, all killed):**

| # | Change | Result |
|---|---|---|
| 1 | N1 `except ConfigurationError` replaced with `except KeyError` | 1 failed |
| 2 | N2 doctor mismatch check replaced with `if False` | 1 failed |
| 3 | F1 fixture condition inverted | 14 failed |

**Configuration impact and audit:** none. No setting, schema, profile or default changes. The new reason code `enhancer_credential_context_refused` is a protocol-bound result string, tested above.

**not_run:** the 14 real-child tests (no `.venv` in the worktree; canonical checkout or CI), `test_flux2_private_http.py:2046`, and the full suite. `mypy` on test files: not part of the project gate; `mypy src` was run.

### Draft lesson N3 (the PM adds it to `tasks/LESSONS_LEARNED.md` at acceptance)

- **Symptom:** 17 unit tests failed in a git worktree (R3-GEN-WIRE noted 10 earlier) because they assumed a project-root `.venv`. A first fix skipped inside a shared test double and broke a mocked lifecycle test on a worker thread, while hiding 18 other tests.
- **Root cause:** tests and helpers treated the canonical checkout layout as universal. A worktree reuses the canonical `.venv` read-only and has none of its own.
- **Prevention rule:** (1) A test that needs the real project interpreter declares it with a fixture that skips on the test thread. (2) Never call `pytest.skip` inside a shared double, a helper or any code that can run on a worker thread. (3) Tests that only need a plausible layout build a synthetic root under `project_tmp`. (4) After adding a skip, run the affected files in a worktree and compare skip counts before and after, so no test that needs no `.venv` goes silent.
