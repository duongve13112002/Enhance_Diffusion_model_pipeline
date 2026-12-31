> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PREEXISTING a1: inherited test failures on the integration base

## Task brief

- **Task name:** R3-PREEXISTING a1.
- **Responsible role:** Developer (QA triage).
- **Task difficulty and assigned model:** medium; Claude Sonnet 5.5 via `sonnet-implementer-medium`.
- **Reasoning effort and reason:** agent default; diagnosis across several unrelated files.
- **Preloaded skills:** config-audit, gpu-live-run, handoff-report (none of the live or runtime parts used).
- **Objective:** reproduce, classify and fix (or report) the failures, errors and slow files that earlier reviews excluded as "pre-existing" on r3-integration `958cde2`. Requirements: R-IDs not changed (test maintenance only).
- **Current status:** TESTING complete for targets 1-6; two findings routed to the PM (below).
- **Scope and affected files:** `tests/unit/test_reviewed_placement_store.py`, `test_auto_reference_a8_storage.py`, `test_support_preview_attempt2_operator.py`, `test_private_flux_evaluation.py`, `test_a3_synthesized_placement.py`, `auto_reference_doubles.py`. No `src/` change.
- **Constraints:** no weakened assertion, no `skip`/`xfail`, no deleted test; high-risk product defects (authorization, evidence binding, pixel integrity) are reported, not fixed.

### Research required before code

Contract changes found with `git log -S` on each failing symbol (table below). No external library behaviour is involved.

### Configuration impact

None: tests only. No setting, schema, profile or runtime literal changed (`git diff --stat -- src configs` is empty).

## Completion report

### Per-target results

| # | Target | Reproduced | Root cause (file:line) | Class | Fix | Before / after |
|---|---|---|---|---|---|---|
| 1 | `test_reviewed_placement_store.py` | yes, 38 setup errors | Fixture replaced `image_correction.reviewed_placement` in `sys.modules` by a bare `ModuleType`; `correction_jobs.py:2424-2426` (`retain_placement_parent_references`, run on every `transition` via `_purge_auto_references_at_job_end:2492`) imports `correction_gate` (which imports `PendingPlacementEvidence`, `auto_reference_stage.py:97`) and `PendingPlacementEvidence` itself from that module. Added by 415b9b7 (2026-10-08, F4 redesign). | stale test | Fixture patches the attributes of the real module with `monkeypatch.setattr` instead of replacing it; no assertion changed | 38 errors -> 38 passed (10.7 s) |
| 2 | `test_b3_tls_qualifier.py` | yes, 9 failed / 75 passed (213 s) | `images_edit_served_evidence.py:804-814` and `:747-752`; see Finding A | product defect (evidence binding) | none, reported | unchanged |
| 3 | `test_auto_reference_a8_storage.py` | yes, 2 failed | `CorrectionJobStore._SCHEMA_VERSION = 9` since 2bc5ad4 (R3-SEMANTIC-DEFAULT a2); tests expected 8 after migration and refused 9 as "future" | stale test | migrated version expected 9; "future" parameter 10 (the -1 case unchanged) | 2 failed -> 24 passed |
| 4 | `test_support_preview_attempt2_operator.py` `*-global` | yes, 3 failed | `global_edits.py:81-102` (65248d3, 2026-10-09) allows a global edit only for untargeted `global` (GL) requirements; the test (f9b442b, 2026-10-05) planned the global edit over the `entity:cat` ledger | stale test | the global case now uses the tag prompt `global:twilight_lighting` (prompt hash re-bound in `prompt_evidence`), so the parent ledger carries a real GL requirement; the plan edit is unchanged | 3 failed -> 10 passed (21.6 s) |
| 5 | `test_private_flux_evaluation.py` | yes, 2 failed | `configs/dev.yaml:1683` orders `qwen-image-images-edit, flux2-klein-images-edit, sdxl-images-edit` since c44532d (R3-QPREF, 2026-10-08) | stale test | expected order and callback map updated; the FLUX-route assertions now index route 1 | 2 failed -> 20 passed (6.5 s) |
| 6a | `test_a3_synthesized_placement.py` | yes: whole file errored at setup (not slow) | (i) `reviewed_placement.py:611` `ordered_service_ids[0] != proposal.service_id`: the fixture's CPU double serves SDXL, dev now leads with Qwen (c44532d); (ii) `reviewed_placement.py:610` compares the recorded planner model with `configured_planner_identity(resolved)[1]` (6dfcecb) while the double reported the wire alias `test-placement-double`; see Finding B | stale test (i, ii) | fixture sets `ordered_service_ids = ["sdxl-images-edit"]`; `ScriptedPlacement` gets a `model` field (default unchanged) and the fixture passes the configured descriptor identity | file now runs: 24 passed in 447 s |
| 6b | `test_auto_reference_authority.py` | yes (slow only) | product path revalidation cost, see "Slow files" | slow, product cost | none | 44 passed in 1123 s |
| 6c | `test_auto_reference_use_guard.py` | yes (slow only) | same | slow, product cost | none | 75 passed in 3723 s |

### Findings routed to the PM (not fixed: evidence binding)

**Finding A (target 2, product defect, evidence binding, B3 external TLS path).** `LocalEditorSettings.require_explicit_profile` (`config.py:2048-2054`) demands `images_generations` in a FLUX managed-local listener. Since 8bfa664/c2305c0, `edit_evidence_projection()` (`config.py:1885`) excludes `images_generations` and `flux_global_edit`, and the qualifier records that projection (`images_edit_qualification.py:3785`). `validate_loopback_external_served_report` parses the recorded `listener` as a full `LocalEditorSettings` (`images_edit_served_evidence.py:747-752`), so a report written by the qualifier for a FLUX route is refused with "its recorded listener settings are invalid". Probe `.tmp/preexisting/probe_b.py` (scratch, deleted): projection of the dev `flux2-klein` listener fails with "FLUX listener must declare images_generations explicitly"; the same holds after removing only `images_generations` from a full dump. Second symptom: `validate_served_report` pops only `images_generations` from a recorded legacy full snapshot (`:809`), but `edit_evidence_projection` also excludes `flux_global_edit`, so a full snapshot of a FLUX listener mismatches (`:813-814`). The test helper `_report` (`test_images_edit_served_evidence.py:186`) records a full dump, which is why 9 FLUX-route cases fail. Switching the helper to the projection is not a fix: it turns the three non-B3 tests that record other listener shapes red and exposes the parse failure above. Fix direction for the PM: parse the recorded listener through a projection model (or re-add `images_generations: null` before validation) and pop `flux_global_edit` symmetrically; this changes a hash-scoped evidence module, so hold it for the requalifying batch.

**Finding B (target 6a, product inconsistency, planner identity).** `auto_reference_stage.py:361` records the placement receipt as `model_id=response.model` (the wire alias, `qwen_client.py:1346` `expected_model=vision.model_alias`), whereas the audit receipt uses `final_response.model_identity or final_response.model` (`audit_service.py:594`). Since 6dfcecb, `validate_proposal_configuration` (`reviewed_placement.py:610`) requires the descriptor identity. Result: whenever `vision.model_alias != vlm descriptor model_id` a placement proposal is published and then refused at acceptance (fail-closed, "placement configuration or implementation changed"). In `configs/dev.yaml` the two are equal (`qwen35-2b`), so dev is unaffected; the test profile (`qwen-operator-test`) exposes it. Whether `OwnedRawResponse.model_identity` is available on `decided.placement_replies[-1]` is not verified. The fixture now reports the canonical identity, which is the production-consistent case.

### Slow files (target 6)

Both files pass unchanged; they are slow, not broken. Timings are wall clock under the slot limiter on a loaded workstation (other agents ran tests at the same time), so use them as order of magnitude.

| File | Result | Wall clock | Slowest items |
|---|---|---|---|
| `test_auto_reference_authority.py` | 44 passed | 1123 s | `test_revocation_leaves_no_derived_candidate_bytes[*]` 90-127 s each (8 cases), `test_identity_missing_authority_uses_the_same_revocation_error` 98 s |
| `test_auto_reference_use_guard.py` | 75 passed | 3723 s | `test_revocation_interleavings_never_dispatch_revoked_bytes` 737 s (Hypothesis, `max_examples=24`), composite `test_revoked_references_never_reach_visual_verification[*]` 97-132 s |
| `test_a3_synthesized_placement.py` | 24 passed | 447 s | first test 71 s; calls 7-37 s; setup about 4 s per test |

Profile (cProfile of `test_parent_revocation_after_encoding_refuses_final_synchronous_admission`, 65 s): this is not fixture cost. About 40 s sits under `ReviewedExecutionRegistry.resolve_placement` (131 calls), which re-runs `_validate_review_binding`, `validate_stored_proposal` (172 calls) and `_load` on every call; below them `CorrectionJobStore._connection` runs 7 794 times and `_validated_database_path` (`correction_jobs.py:3275`) calls `resolve_project_path` 23 386 times (14 s cumulative; 126 922 `nt._getfinalpathname` calls, 6.9 s self time). The remaining time is SQLite execution, file reads and SHA-256. Nothing is rebuilt per test that a shared fixture could remove: each test needs its own store, and the `inherited` setup is about 4 s.

Not changed, and why: caching the path validation or the proposal validation would weaken per-call TOCTOU and revocation checks (authorization and storage safety, high-risk), and lowering `max_examples` or the parameter sets would change what is asserted. Recommended PM routing: a separate product task to validate the store paths once per store identity (stat identity re-check instead of full link resolution per connection) with its own security review; until then run these three files in the code-freeze full suite with a per-file budget of at least 1 h (`use_guard`) and 20 min (`authority`).

### Sibling sweep

- `sys.modules` replacement of an `image_correction.*` module: `rg "ModuleType\(\"image_correction|setitem\(sys.modules|sys.modules\["` over `tests/` finds no other replaced project module (other hits stub third-party or script modules).
- Dev route order in tests: no other test indexes `ordered_service_ids` of dev positionally (`test_vlm_selection_a2.py:132` reads `[0]` of the profile itself).
- Schema-version literals: only `test_semantic_default_a2.py:606` sets `schema_version = 8` (a migration source, still valid).
- Global-edit fixtures: other tests that build global plans already use GL ledgers (`test_semantic_default.py`, `test_reviewed_ledger_attempt2.py`).

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Which commit changed each contract? | `git log -S` in this worktree: 415b9b7 (F4/`PendingPlacementEvidence`), 2bc5ad4 (schema 9), 65248d3 (global allowlist), c44532d (dev order), 6dfcecb (planner identity), 8bfa664 and c2305c0 (Edit projection), 3f507a5 (`configured_planner_identity`) | raw diffs of the cited lines | each failure maps to a later contract change; tests predate it | source-verified |
| Do the failing cases pass only because of order or environment? | reproduced each target in isolation through the slot limiter | raw output | all deterministic; none is Windows-account or missing-artifact specific | experiment |

### Mutants

None: no product line changed.

### Checks

| Command | Result |
|---|---|
| `ruff format --check` on the 6 changed files | `6 files already formatted` |
| `ruff check` on the same files | `All checks passed!` |
| mypy on changed `src` files | not_run: no `src` change |
| pytest per target, through `test_slot.py`, `-o pythonpath=<worktree>/src`, basetemp under `.tmp/preexisting/` | see table above |
| `tests/unit/test_images_edit_served_evidence.py` + `test_b3_tls_qualifier.py` with a trial helper change | trial reverted (Finding A); working tree holds no such change |
| full suite | not_run (policy) |

### Configuration audit

No changed operational value (tests only); no row required.

## Handoff

- **Current status:** TESTING done; REVIEWING next. Two findings need PM routing.
- **What was already done:** targets 1, 3, 4, 5 and 6a fixed in tests and green; targets 2 and 6a-product root-caused (Findings A, B); no commit.
- **What the next agent must do:** route Finding A (evidence-binding fix in `images_edit_served_evidence.py`/`config.py`, then the 9 B3 cases turn green without test edits) and Finding B; decide on the slow product path below.
- **What must not be repeated:** do not "fix" Finding A by recording the projection in the shared test helper; do not replace a project module wholesale in `sys.modules` in a fixture.
