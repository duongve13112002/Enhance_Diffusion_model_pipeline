> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-BASE-FIX attempts 1+2: first review (Claude Opus 5.5, effort high)

Scope: `git diff 12e6ecf 869bf81` (src: `cli.py`, `config.py`, `images_edit_served_evidence.py`, `vlm_selection.py`; 7 test files). Reviewer did not write this code.

## Verdict: FAIL (one P2, F1)

C5, C6 and C2-C4 are correct; F1 is a new worktree failure plus over-skipping caused by where the C1 skip was placed.

## Findings

| ID | Sev | File:line | Exact steps | Observed vs expected | Minimal fix | Evidence | Class and sibling sweep |
|---|---|---|---|---|---|---|---|
| F1 | P2 | `tests/unit/test_editor_process.py:135-140` (`FixtureProcess._start`) | In the worktree (no `.venv`): `pytest -n 2 tests/unit/test_linux_process_ownership.py` (slot limiter). Then, on a copied tree with only the `_start` skip removed: same test, and the A/B comparison of `test_editor_process.py` + `test_linux_process_ownership.py` with and without the skip | **Observed:** `test_prelaunch_failure_reaches_the_service_caller_and_keeps_service_healthy_mock` FAILS with `ServiceDeadlineError` after 2 s, plus a `PytestUnhandledThreadExceptionWarning` (`Skipped` raised in thread `inference-batch-0`). It passes (1 passed, 1.10 s) without the skip. The A/B run also shows that 18 tests pass without `.venv` (they mock spawn or the interpreter) but are now skipped, including `test_missing_project_interpreter_before_spawn_recovers_mock`. Only 14 tests really need `.venv` (13 real-child tests in `test_editor_process.py` and `test_windows_editor_callsite_owns_venv_interpreter_and_descendant`). **Expected:** the C1 fix skips only tests that launch the real interpreter, leaves the mocked lifecycle tests running in worktrees, and adds no new worktree failure. The task file's "delta set green" omits `test_linux_process_ownership.py`, which is the main `FixtureProcess` consumer | Remove the skip from `_start`. Add a `real_venv_project_root` fixture (or helper) that skips when `project_root/.venv` is absent, and use it only in the 14 real-child tests. Never call `pytest.skip` from a path that may run on a service worker thread | reproduced (worktree run twice; base behaviour A/B on a copied tree) | **Class:** a skip placed in a shared test double instead of at the test that needs the precondition, so it (a) fires off the test thread and (b) hides tests that don't need the precondition. **Sweep:** `test_flux2_private_http.py:2045` skips at test start on the main thread and its test really launches `.venv` python: fine. The `FixtureProcess` users are in `test_editor_process.py` and `test_linux_process_ownership.py` (5 import sites); results are listed above. CI (`cpu-ci.yml:57` creates `.venv` at the checkout root) and the canonical checkout never skip, so no CI coverage is lost |

### Non-blocking notes (P3 or suggestions)

| ID | Sev | File:line | Note | Suggested fix |
|---|---|---|---|---|
| N1 | P3 | `prompt_enhancement.py:634-637` | The new `role_settings` gate raises `ConfigurationError("service credential context ...")`, which is a `ValueError` (`config.py:426`). `from_settings` catches `ValueError`, so a tampered test-mode context becomes `unavailable("enhancer_setup_unsupported")` rather than a refusal. Before this diff, a duck-typed context crashed with `AttributeError`. This still fails closed: no credential is loaded, and every other consumer (the Qwen, editor and SAM factories) raises. But the reason code mislabels a security refusal as unsupported setup. Reasoned: `role_settings` → gate → `except ValueError`. `requirement_runtime` checks the type first, so it is not affected | Add `except ConfigurationError: raise` before `except ValueError`, or record a distinct reason |
| N2 | P3 | `tests/unit/test_cli.py:15-38` | The positive doctor test now monkeypatches `sys.prefix` to a synthetic `.venv`, so CI no longer checks the real interpreter-equals-project-venv path end to end. The mismatch branch (`cli.py:567-568`) has no test, before or after this diff, so this is not a regression | Add a test where `sys.prefix` differs from the synthetic `.venv` and expect `failed`/2 |
| N3 | P3 docs | `tasks/LESSONS_LEARNED.md` | "Tests assume a project-root `.venv`" has recurred (R3-GEN-WIRE noted 10 environmental base failures; now C1 has 17). Per §9, a lesson is due at acceptance (PM) | Add symptom, root cause and the rule "skip at the test that needs the real interpreter, never inside a shared double" |

## Focus checks (all requested dimensions)

- **C5 `normalize_listener_evidence_projection` / `validate_served_report`:**
  - The typed projection equals the old `model_dump(exclude={3 policies})`, so writer and hash bytes are unchanged (probe). The constant is exactly the 3 policies (probe).
  - A legacy full `model_dump` snapshot of the FLUX listener is accepted (probe; tracked tests at lines 295, 654 and 671 also use full dumps).
  - Every bound top-level key of the FLUX listener projection is refused with "other listener settings" when dropped, changed or given an extra sibling key, and so is a nested extra key under `service` (probe, 0 accepted).
  - A non-Mapping or missing `listener` (None, list, str, int, absent) is refused with "recorded no listener settings". The old code also refused these, through the inequality.
  - The only behaviour change: a recorded `flux_global_edit` key is now ignored, as the writer has always done. No path accepts a changed bound field.
  - Sweep: every other listener evidence site uses the typed `edit_evidence_projection()` and is unchanged by construction: `flux2_private_http.py:673`, `qwen21_qualification.py:2367`, `images_edit_qualification.py:3859`, `wp8_live_process.py:750`, `managed_service_server.py:639` (`global_edit_listener_projection`). `generation_listener_digest` keeps its own allowlist. `validate_loopback_external_served_report:754` re-validates the recorded projection and then compares it through the same function.
- **C6 `role_settings` gate:**
  - It runs before any `resolved` field read: mutant M2 (gate moved after `vlm_source_config_json`) is killed. A probe shows a test-mode duck is refused with "credential context is missing" without accessing `vlm_source_config_json`.
  - Normal mode is unchanged: a probe shows the gate is never called, and the old `AttributeError` still occurs for a duck.
  - No secret is read or logged: `project_service_secret_loader` only revalidates and resolves the temp root; `SecretLoader` reads only in `.load()` (`secrets.py:74-99`).
  - Every caller is covered: `qwen_client` x5, `requirement_runtime` x2, `prompt_enhancement` (N1), `vlm_selection` x3. The recursive `role_call_identity(selected)` keeps a typed context with the verified root (`vlm_selection.py:339,344-349`).
- **C1:** both skips are conditional on `project_root/.venv` absence, so they are inert in CI and the canonical checkout. The doctor `ProjectPathError` (a `ValueError` subclass) → fixed JSON `failed`/2, with no path leak. The placement defect is F1.
- **C2-C4:** `preservation_mode: "semantic"` and `allow_global_edit: False` are valid schema values. `LocalEditorSettings.allow_tf32: StrictBool = False` (`config.py:2005`) is unchanged; other `allow_tf32` fields stay `StrictBool`. The external helper keeps `False`.
- **Weakened tests?**
  - `_report` now records the production projection, matching the writers, and full-dump legacy cases remain.
  - The worker-environment test moved to a synthetic root with identical assertions (diffed against `12e6ecf`).
  - Doctor: see N2.
  - No assertion was removed or loosened, apart from the over-skip in F1.

## Coverage

| Dimension | Findings |
|---|---|
| Correctness (C5 binding, C6 gate, doctor) | none |
| Edge and failure paths | N1 |
| Security and secrets (no `.secrets` access; gate reads no secret) | none |
| Evidence binding (served report, sibling hash sites) | none |
| Configuration audit (no setting changed; constant `protocol-bound`, gate `safety-bound`, test values `test-only`) | none; classifications agreed |
| Lifecycle and cleanup (Skipped in a worker thread) | F1 |
| Tests (coverage, weakening, worktree vs CI) | F1, N2 |
| Docs (`STATUS`/notes deferred to acceptance) | N3 |

## Checks run (worktree, slot limiter, `-n 2`, import origin asserted)

| Command | Result |
|---|---|
| `pytest` on `test_cli`, `test_editor_process`, `test_images_edit_served_evidence`, `test_vlm_diagnostic_config`, `test_wp12_service_boundary`, `test_loopback_composition_security`, `test_linux_process_ownership`, `test_flux2_private_http` | 1 failed (F1), 909 passed, 52 skipped (run twice, identical) |
| `pytest` on `test_prompt_enhancement_modes`, `test_requirement_runtime`, `test_vlm_selection_a2`, `test_correction_review_operator` (gate callers) | 100 passed |
| Probes `test_zz_review_probes.py` (copied tree, 14 cases) | 14 passed |
| Skip A/B on copied tree (`test_editor_process` + `test_linux_process_ownership`, skip removed vs present) | removed: 14 failed (need `.venv`); present: 1 failed, 18 hidden tests listed in F1 |

## Mutants (copied allowlist tree, focused tests only)

| # | Change | Tests | Result |
|---|---|---|---|
| M2 | `role_settings` gate moved after the first `resolved.vlm_source_config_json` read | `test_loopback_composition_security -k qwen_factory` | killed (3 failed) |
| M3 | `max_batch_size` added to `EDIT_EVIDENCE_EXCLUDED_POLICIES` | `test_images_edit_served_evidence`, `test_image_generation_followup` | killed (`test_edit_projection_preserves_all_shared_and_edit_fields`) |

The third mutant budget was used for the base A/B of the `_start` skip (F1).

## not_run

- ruff and mypy: no concrete suspicion (the author ran them).
- `test_r3_precision*`, `test_r3_gen_8gb_profile`, `test_vlm_selection`, `test_qwen_client`: the author ran them and their files are unchanged in the delta. The gate callers were covered by the 100-test run above.
- Real-child `FixtureProcess` tests and the flux2 Windows launcher test: need `.venv` (canonical checkout or CI).
- Full suite: worktree rule.

## Handoff

- **Current status:** review complete; FAIL on F1 (P2); N1-N3 are non-blocking.
- **What was already done:** full delta review, probes, 2 mutants, skip A/B; scratch removed.
- **What the next agent must do:** fix F1 (move the skip to a fixture on the 14 real-child tests), rerun `test_editor_process.py` and `test_linux_process_ownership.py` in a worktree, and optionally address N1 and N2. The PM adds the N3 lesson at acceptance.
- **What must not be repeated:** the C5 field-binding sweep and the C6 ordering checks (probes above); the delta tests other than the two F1 files.
