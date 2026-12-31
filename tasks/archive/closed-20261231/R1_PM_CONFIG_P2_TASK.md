> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 PM Configuration P2 Closure

## Task brief

- **Task name:** R1-Config-P2 reject duplicate managed service IDs and endpoint aliases.
- **Responsible role:** PM / Developer direct small fix.
- **Task difficulty and assigned model:** Bounded medium; PM direct, no delegated model.
- **Reasoning effort and reason:** Medium; exact config canonicalization and fail-fast validation require focused edge tests but no new architecture.
- **Objective:** Close the two source-backed P2 findings in [independent QA](R1_ROUTE_INTEGRATION_QA_TASK.md) before committing the named-route slice.
- **Current status:** Windows integration passed 2,207 tests/85.06% branch coverage before this fix. CI and live gates remain open.
- **What was already done:** Named route settings and server dispatch exist. QA reproduced duplicate `local_services[*].service.service_id` values that fail only at server startup and `/v1` versus `/v1/` aliases that pass the raw-string distinct-endpoint check.
- **Scope and affected files:** `src/image_correction/config.py`, `tests/unit/test_r1_local_routes.py`, this brief and PM status/audit/report notes. No other runtime module, model or cloud call.
- **Expected output:** Full `EditorSettings` validation rejects duplicate nested managed service IDs, including profiles without correction enabled. Correction composition compares the canonical `validate_base_url` output for distinct project-editor route endpoints. Both failures have exact full-profile tests; distinct valid routes remain accepted.
- **Acceptance criteria:** Focused configuration/named-route tests, full Python/coverage threshold, Ruff/format, Flake8, strict mypy, compile, pip check and diff check pass. Windows/Ubuntu CI is then observed separately. No false production FLUX/Gemini claim.
- **Constraints and security cautions:** No `.secrets` access, model/GPU/cloud call, external write or global artifact. Use project `.venv` and project-local temp/cache.
- **What must not be repeated:** Qwen embedding v9, C06 paid calls, live editor qualifications and full frontend browser suite for this bounded config fix.

### Configuration impact

`editor.local_services[*].service.service_id` and `editor.services[*].base_url` are existing validated configuration paths in `src/image_correction/config.py`; examples are `configs/external-editor.example.yaml` and `configs/flux2-klein-native-mask.example.yaml`, with the two-route positive profile in `tests/unit/test_r1_local_routes.py`. This fix changes validation only, not operational defaults or runtime values. Non-default failure tests must use duplicate nested service IDs and alternate URL spellings of one endpoint. `validate_base_url` canonicalization is an existing protocol function; no new literal endpoint policy is introduced. The dedicated two-managed C06 example remains a separate release gate until private FLUX is integrated.

## Completion report

- **Work completed:** Added fail-fast uniqueness validation for nested managed editor service IDs and compared canonical project-editor route endpoints at correction profile validation. Added duplicate-ID tests with correction enabled and disabled, plus `/v1` versus `/v1/` alias rejection.
- **Result and evidence:** `test_r1_local_routes.py` plus `test_config.py` passed 124 tests. The final Windows full suite passed 2,210 tests/13 expected skips/85.07% branch coverage; separate coverage threshold exit zero. Full Ruff/format, Flake8, strict source mypy, compileall, pip check and diff check passed. No service, model, GPU, secret or cloud call was made. Windows/Ubuntu CI remains a separate gate.
- **Important changes and reasons:** Reused the existing `validate_base_url` normalizer so config identity equals the client transport identity. Checked nested service IDs in `EditorSettings` so even a profile without the correction service rejects an ambiguous managed runner before startup.
- **Problems, risks and remaining work:** The dedicated two-managed C06 example remains pending private FLUX integration; SDXL evidence is stale and FLUX/Gemini routes remain incomplete. This bounded validation fix does not change those statuses.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Managed service ID uniqueness | `editor.local_services[*].service.service_id` | Full `EditorSettings` rejects duplicate nested managed IDs, with or without correction | Named-map external/FLUX examples; two-local positive test profile | `test_named_local_routes_reject_duplicate_managed_service_ids` tests both full correction and no-correction profiles | Configurable existing identity; uniqueness is a safety invariant |
| Canonical endpoint uniqueness | `editor.services[*].base_url`, `allow_remote_endpoint` | Existing `validate_base_url` canonicalization precedes endpoint-set comparison | Existing route examples; two-local positive test profile | `test_named_local_routes_reject_normalized_endpoint_alias` uses non-default trailing-slash alias; distinct two-route test still passes | Configurable endpoint; canonical `/v1` is protocol-bound |

## Handoff

- **Current status:** Both P2 validation findings fixed with focused and full Windows/static checks; fresh Windows/Ubuntu CI pending.
- **What was already done:** Independent QA documented exact reproductions; PM implemented canonical endpoint and nested-ID fail-fast checks without new deployment defaults.
- **What the next agent must do:** PM reviews staging/secret exclusions, commits/pushes the scoped slices and observes Windows/Ubuntu CI before starting private FLUX/Gemini work.
- **What must not be repeated:** No live C06/cloud/model work for this config task, and do not infer full multi-route qualification from profile validation.
