> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PREEXISTING a1 review (Claude Sonnet 5.5, sonnet-qa-medium, 2026-10-09)

Saved by the PM from the reviewer's reply. Reviewed `4940c23` against `958cde2`. Verdict: **PASS** (no finding in the diff; two product findings for routing).

## Objective results
- Targets 1, 3, 4, 5, 6a are correct updates of stale tests; no assertion weakened, skipped or deleted:
  - 1: fixture patches attributes of the real `reviewed_placement` module (the bare `ModuleType` broke the lazy `PendingPlacementEvidence` import at `correction_jobs.py:2426`); 38 pass.
  - 3: `_SCHEMA_VERSION = 9` (`correction_jobs.py:505`); future case 10; refusal of a future schema still asserted.
  - 4: `global_edits.py:81-102` needs untargeted GL requirements; prompt `global:twilight_lighting`, prompt SHA rebound, assertions unchanged.
  - 5: dev order Qwen, FLUX, SDXL (`configs/dev.yaml:1683`); FLUX assertions index route 1; eligibility assertions kept.
  - 6a: fixture pins the first route to the SDXL double reporting the configured descriptor identity (`reviewed_placement.py:610-611`); does not hide Finding B.
- `ScriptedPlacement.model` default equals the old hardcoded value; callers in `test_auto_reference_synthesis.py` (12), `test_r3_a3_merge.py:117`, `test_a3_synthesized_placement.py:137` unchanged in behaviour.
- Slow-file diagnosis plausible (per-connection `_validated_database_path` / `resolve_project_path`, `resolve_placement` revalidation); not caching is justified (per-call TOCTOU and revocation checks).

## Product findings (route separately; not caused by this change)
| ID | Sev | Where | Finding | Evidence | Minimal fix |
|---|---|---|---|---|---|
| A | P2 | `images_edit_served_evidence.py:747-752`, `:804-814` vs `config.py:1883-1885`, `:2048-2054` | The qualifier records `edit_evidence_projection()` (`images_edit_qualification.py:3785`, drops `images_generations` and `flux_global_edit`); `validate_loopback_external_served_report` re-parses it as full `LocalEditorSettings`, and `require_explicit_profile` refuses a managed-local FLUX listener without `images_generations`. Legacy snapshot path pops only `images_generations`, so a full FLUX snapshot mismatches at `:813-814`. Fail-closed false refusal. | reproduced (probe on the dev FLUX listener) | parse the projection with a tolerant model or restore `images_generations: null`; also pop `flux_global_edit`. Hash-scoped: hold for the requalifying batch. |
| B | P2 | `auto_reference_stage.py:361` vs `audit_service.py:594`, `reviewed_placement.py:610` | Placement receipt records `response.model` (wire alias); acceptance compares the configured planner identity; with alias != descriptor `model_id` a published proposal is refused at acceptance. `OwnedRawResponse.model_identity` is available (`qwen_client.py:1235-1239`). Fail-closed; dev unaffected (equal values). | reasoned | `response.model_identity or response.model`; test with a differing alias. |

## Commands
Four edited files (`-n 2`): 92 passed (38 + 24 + 10 + 20). `test_a3_synthesized_placement.py`: 24 passed in 268 s. One CPU probe for A.

## not_run
`test_auto_reference_authority.py`, `test_auto_reference_use_guard.py` (slow), `test_b3_tls_qualifier.py`, `test_images_edit_served_evidence.py` (A covered by probe), ruff, mypy, mutants (no product line), full suite.
