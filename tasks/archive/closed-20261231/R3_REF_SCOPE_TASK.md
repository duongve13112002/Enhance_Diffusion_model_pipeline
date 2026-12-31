> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-REF-SCOPE: edit path may call concept retrieval; label the reference-stage failure (decision 553)

Kind: fix (authorization scope, high-risk). R-IDs: R-261 (intent first; unverifiable results never pass), R-236 (labelled, budgeted Claude path; the rerun budget). Decisions: 545 (demo Haiku window), 546 (demo-2 source), 551 (schema diagnostics), 553 (this task).

## User words

- "Tui chọn B nha" on board question `q-20261031-demo2-edit7`, whose option B read: grant `concepts:retrieve` to the `correction_retrieval` principal in the committed example and the local profiles, with a test, give the auto-reference stage a clear failure label, then one demo-2 rerun with at most 2 Haiku calls.

## Evidence (live, demo 2 edit7, 2026-10-31 13:56)

- Haiku planning passed the schema on the first try (7 requirements, coverage trusted). The gate then ended `auto_reference_stage_failed`.
- Knowledge service log `runs/r3-smoke517-edit4-logs/knowledge.out`: `POST /knowledge-v1/concept-retrieval HTTP/1.1 403 Forbidden`.
- `src/image_correction/knowledge_service_identity.py::_SERVICE_ROUTES` requires `concepts:retrieve` for that route. Principal `correction_retrieval` holds only `auto_bundles:create`, `auto_bundles:read`, `auto_bundles:blobs:read`, in the local demo profile and in the committed `configs/evaluation/r3-gen-8gb.example.yaml` (lines ~1744-1749). So the merged edit path cannot work with any committed profile: a product configuration bug.
- `src/image_correction/correction_gate.py` (~1133-1190) returns `_blocked(..., "auto_reference_stage_failed")` at three sites (concept-input exception, stage exception, inconsistent result) and drops the exception class, so the 403 was invisible in the run evidence.

## Scope

1. **Scope grant.** Add exactly `concepts:retrieve` to `correction_retrieval` in every committed profile and overlay that declares that principal and whose edit path reaches concept retrieval. No other scope, principal, route or middleware change. Re-pin every digest pin the profile change moves.
2. **Fixed failure label.** Each of the three `auto_reference_stage_failed` sites records a fixed, distinct detail label in the blocked result and its evidence (for example the stage step and the exception class name from an allowlist, or `http_403`-style status class), never the exception message, URL, credential or input text. The top-level reason code stays `auto_reference_stage_failed`.
3. **Tests.** (a) A configuration test that every committed profile wiring the edit auto-reference stage gives `correction_retrieval` the scopes its routes require (derive the required set from `_SERVICE_ROUTES`, not a copied list), so a future missing scope fails CI; (b) a refusal test: without the scope the knowledge service still answers 403 (the middleware is unchanged); (c) one test per gate site for its label, plus a property test that the label never contains input text.

## Out of scope

- No new principal, no wildcard scope, no change to `knowledge_service_identity.py` logic, no retry or deadline change, no prompt change. No rerun, GPU, network or paid call (the PM patches the local profiles and runs demo 2 after the merge).

## Notes for the PM

- Step 0 must say whether the intended design is a separate principal for concept retrieval on the edit path (check `R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md`, `R3_AUTO_RETRIEVAL_DESIGN.md`, `auto_reference_client.py`, `config.py`); if it is, stop and report: the user chose the grant, so a different design needs the user.
- Say whether any changed file is FLUX-scoped (`test_evidence_hash_scopes`) or digest-pinned: a FLUX-scoped change needs a requal before demo 2.

## Step 0

### Design check (task Notes)

- The intended design is the SAME principal: `merged-concepts*.example.yaml` set `merged_vlm.concepts.api_key_file` to `.secrets/knowledge-correction.api-key` ("the correction_retrieval principal's key (it holds concepts:retrieve in the knowledge overlay)"); `test_concept_wiring_config.py:165` pins that the client key file is the holder's. No separate edit-path principal exists, so no stop on that ground.
- **Blocker found instead (source-verified):** the grant already exists in `configs/overlays/concept-retrieval.example.yaml:72`, `concept-retrieval.h200.example.yaml:69` and `vast-knowledge-service.yaml:43` (both principals). Every base profile keeps `knowledge.concept_retrieval: null` and `config.py::_validate_concept_retrieval` (6718-6723) refuses a principal holding `concepts:retrieve` while it is null. So adding the scope to `r3-gen-8gb.example.yaml` (and dev, linux-h200, the r1-*, external-*, services/knowledge) would make those profiles fail to load, and `test_concept_wiring_config.py:413/434` pin that refusal. The 403 means the demo stack mounted the route with a holder, but the `correction_retrieval` key lacked the scope: a local-profile/overlay-stack gap, not a missing grant in a committed overlay.

### 1. Unknowns and failure modes

- Base-profile grant is unloadable (above); the only ways to satisfy "grant in the committed example" are (a) enable `concept_retrieval` in that example (breaks "committed profiles keep it null", `README.md` line ~402, many pin tests), or (b) relax the config.py validator (out of scope: no logic change to identity; also FLUX-scoped).
- `correction_gate.py` is in all four evidence-scope tuples (`flux2_private_http.py:394`, `gemini_reference_smoke.py:307`, `images_edit_served_evidence.py:416`, `qwen21_qualification.py:507`): the label change is FLUX-scoped, so the PM requalifies before demo 2. `config.py` is also scoped if touched.
- Digest pins: any YAML change moves profile digests in `test_object_fit_config.py` (dev.yaml, linux-h200.yaml pinned) and the other pin suites; overlay-only changes (none needed) would not.

### 2. Questions (ranked)

1. Is the intended fix the demo-stack overlay order instead? Proposed: the demo-2 stack applies `concept-retrieval.example.yaml` (or `vast-knowledge-service.yaml`) over `knowledge.example.yaml`; the PM fixes the local profile (out of my scope). Then item 1 is committed-file no-op: ZERO committed profile edits.
2. If the user still wants a base-profile grant: pick (a) or (b) above. Proposed: neither; keep it null.
3. Replace scope item 3(a) test by: for every committed profile/overlay stack that sets `merged_vlm.concepts` or enables the edit auto-reference stage, the `correction_retrieval` scopes in the composed knowledge profile include every scope in `_SERVICE_ROUTES` for the routes that client calls (derived, not copied). Proposed: yes.

### 3. Plan (after go; no committed YAML change unless Q1/Q2 says otherwise)

- Label design (`correction_gate.py`): `_blocked(...)` gets a fixed `detail` token in the blocked result and evidence, reason code stays `auto_reference_stage_failed`. Format `<site>:<class>`, `site` in {`concept_input`, `stage_run`, `stage_result`}; `class` = exception class name only if in a fixed allowlist (`HTTPStatusError`-style mapped to `http_<status class>`: `http_401|http_403|http_5xx|timeout|connect|other`), else `other`; `stage_result` is the constant `inconsistent_result`. Never `str(exc)`, URL, headers or input text. I will first read how the stage/client raise (`auto_reference_client.py`, `_blocked`) to choose the exact allowlist and whether the blocked dataclass already has a free-text-free detail field.
- Tests: (a) derived-scope config test per Q3; (b) refusal: knowledge server returns 403 for a principal without `concepts:retrieve` (reuse the identity test harness, middleware unchanged); (c) one test per gate site for its label + Hypothesis property: label ∈ closed set for any exception message/class.
- Finish line: named test sets green via `test_slot.py -n 2`; Ruff+mypy once on changed files; 3-8 mutants on label mapping and site assignment; `test_evidence_hash_scopes` unchanged-pass (no new module).

### Step 0 outcome (PM go)

Q1 yes: no committed YAML change; the committed overlays already grant `concepts:retrieve` to `correction_retrieval`, so decision 553's grant lands in the PM's local stack. Q2: neither (base profiles keep `concept_retrieval: null`, validator unchanged). Q3 yes: derived-scope test over every committed overlay stack. Label plan approved.

## Steps

1. `correction_gate.py`: closed vocabulary (`AUTO_REFERENCE_FAILURE_*`), `_auto_reference_failure_detail`, `_client_failure_class`; each of the three `auto_reference_stage_failed` sites adds `auto_reference_failure:<site>:<class>` as a second reason code (same pattern as `audit_error:<code>`, `merged_vlm_unavailable:<code>`). No new field or module, so no digest, scope tuple or outcome byte shape changes.
2. Tests: `test_auto_reference_failure_label.py` (3 gate-site tests + 403 class + parametrised mapping + 2 Hypothesis properties), `test_reference_scope_stacks.py` (3 stacks derived from `_SERVICE_ROUTES` and `flow-profiles.json`, a negative control, per-route 403 refusal), `test_auto_reference_stage.py` expectation updated for the new second code.

## Class allowlist (read from the code)

`AutoReferenceClientError` / `ConceptRetrievalClientError` carry a grammar-bound `.code` (`^[a-z][a-z0-9_]{0,63}$`): `service_identity_forbidden` and `knowledge_http_403` -> `http_403`, `knowledge_http_401` -> `http_401`, other 4xx/5xx -> `http_4xx`/`http_5xx`, `knowledge_timeout`/`deadline_exceeded` -> `timeout`, any other code -> `client_error`. Builtins: TimeoutError, ValueError, TypeError, LookupError, OSError, RuntimeError; anything else `other`. The stage catches client errors itself and returns codes, so at the gate these classes are reached only by an unexpected raise; the mapping still covers them. Site 3 is the constant `inconsistent_result`.

## Findings for the PM

- **Likely root cause of the demo-2 403 in the local stack:** list values are replaced when overlays merge. `concept-pool-route-a.example.yaml` lists `correction_retrieval.scopes` WITHOUT `concepts:retrieve`; applied after `concept-retrieval*.example.yaml` it drops the grant (only `vast-knowledge-service.yaml`, applied last, restores both). A local profile built that way answers 403 on concept-retrieval. Check the local stack's overlay order or scopes list.
- The merged-concept client swallows its own `ConceptRetrievalClientError` (`merged_concept_source.py:224`, "no concepts"), so a concept 403 alone does not raise at the gate; the label shows what does raise.
- FLUX-scoped: `correction_gate.py` is in all four evidence-scope tuples (`flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`): requal before demo 2. `test_evidence_hash_scopes` passes (no new module). No profile digest pin moves (no YAML change).
- Docs (once, at acceptance, by the PM): `contracts`/notes that list gate reason codes may add `auto_reference_failure:<site>:<class>`; not edited by me.

## Checks

- Tests, once (`test_slot.py`, `-n 2`): `7210 passed, 4 skipped` in 626 s (new files, `test_auto_reference_stage`, config sweep set, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites, knowledge identity/server/concept route tests, concept wiring/pool/generation retrieval config, 57 correction_gate importers). Skips: symlinks unavailable, Linux procfs, worktree has no own `.venv`, absent ignored diagnostics. Log: `.tmp/ref-scope/run1.log`. After that run only cosmetic edits (import order, line wraps, type annotations in the two new test files) were made; those two files were re-checked with Ruff/mypy but not re-run as tests.
- Ruff: `ruff format --check` "4 files already formatted" (gate + 3 tests), `ruff check` "All checks passed!". mypy (`--follow-imports=silent`): the two new test files "Success: no issues found in 2 source files"; `correction_gate.py` clean; one pre-existing error at `test_auto_reference_stage.py:435` (`PlannerImage | None`, not my line).
- Mutants (10, scratch copy, focused tests): all KILLED (M1 site swap, M2 403 body code unmapped, M3 401 class, M4 5xx boundary, M5 timeout class, M6/M7 detail removed at site 3/1, M8 exception text leaked, M9 overlay loses scope, M10 vast overlay loses scope). Log: `.tmp/ref-scope/mutants.log`.
- `not_run`: GPU, network, paid calls, live knowledge service, the demo-2 rerun.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `correction_retrieval` holds `concepts:retrieve` | `knowledge.auto_bundle.principals.<id>.scopes` | `config.py::_validate_concept_retrieval` (holder iff route enabled); scopes within `KNOWLEDGE_AUTO_BUNDLE_SCOPES` | already in `concept-retrieval.example.yaml`, `.h200.example.yaml`, `vast-knowledge-service.yaml`; no profile change | override: `test_every_overlay_stack_gives_its_consumer_the_scopes_its_routes_need[example,h200,vast]`; refusal: `test_a_stack_without_the_concept_scope_is_reported_missing`, `test_without_its_scope_each_route_still_answers_403[*]`, existing `test_concept_wiring_config.py:413/434` | Configurable (profile value); no new key |
| Failure label vocabulary (`auto_reference_failure:<site>:<class>`) | none: fixed diagnostic | closed set checked by `test_the_label_stays_in_the_closed_set_and_ignores_the_message`, `test_any_client_code_maps_into_the_closed_set`, unknown site refused (`test_an_unknown_site_is_refused`) | n/a | n/a: no user choice, no deployment value | protocol-bound |
| `AUTO_REFERENCE_FAILURE_SITES` / `_CLASSES`, `_HTTP_STATUS_CODE`, `_TIMEOUT_CLIENT_CODES`, status 401/403 and 500 boundary | none | covered by the mapping tests above | n/a | n/a | protocol-bound (HTTP status classes and the knowledge clients' fixed codes) |
| prefix `auto_reference_failure`, reason `auto_reference_stage_failed` | none | `test_the_three_sites_and_every_class_form_a_valid_closed_reason_detail` | n/a | n/a | protocol-bound |
| Test constants (`Bearer test-key`, sample paths, `SECRET` text) | n/a | n/a | n/a | n/a | test-only |

### 4. Configuration impact

If Q1 holds: no profile key, no committed profile change; label tokens are protocol-bound (closed diagnostic vocabulary). If the PM insists on a profile change: list = `configs/evaluation/r3-gen-8gb.example.yaml`, `r3-gen-8gb-correction.example.yaml`, dev, linux-h200 and the other 11 base profiles, all refused by the validator unless (a)/(b).
