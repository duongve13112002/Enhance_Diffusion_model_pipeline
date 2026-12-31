> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Named-Route and Candidate-Progress Independent QA

## Task brief

- **Task name:** R1-Route-QA independent hard review of the two new runtime slices.
- **Responsible role:** Independent QA / security reviewer.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol.
- **Reasoning effort and reason:** High; route identity, rights/cost, durable progression and artifact evidence have release-critical cross-module failure modes.
- **Objective:** Review the current uncommitted diff in named local/external route composition and candidate progression for P0-P2 defects, with emphasis on unauthorized provider calls, wrong-route model identity, crash/restart, concurrency, lifecycle and configuration audit completeness. This is independent of the implementation owners.
- **Current status:** PM's Windows integration run passed 2,207 tests/13 expected skips and 85.06% branch coverage; Ruff/format, Flake8, strict source mypy, compile and pip check pass after mechanical formatting. No new cross-platform CI, live image or GPU gate exists for this diff.
- **What was already done:** The two owner handoffs and audits are in [local routes](R1_LOCAL_EDITOR_ROUTES_TASK.md) and [candidate progression](R1_CANDIDATE_PROGRESS_TASK.md). The [prior route audit](R1_ROUTE_REACHABILITY_AUDIT_TASK.md) documented original blockers. FLUX private and Gemini durable routes remain incomplete; legacy SDXL qualification report is stale.
- **Scope and affected files:** Read-only review of `src/image_correction/config.py`, `correction_production.py`, `managed_service_server.py`, `candidate_coordinator.py`, related tests/profiles and exact callers. Add a concise findings/evidence/handoff section here only; do not edit runtime, tests or shared status. No model, cloud, service or secret access.
- **Expected output:** Ranked actionable findings with exact source/test location and exploit/incorrect-state sequence; distinguish confirmed defects from open limitations and suggestions. Report any missing override/failure test or ignored setting. State if no P0-P2 is found in the inspected scope, without calling the system production-ready.
- **Acceptance criteria:** Independently inspect the diff and nearby caller contracts, not just run existing tests; cover positive and negative route selection, external evidence replacement, SDXL legacy compatibility, capacity-one/concurrent limits, zero-call skip crash recovery, visual-to-paid progression, cleanup and provenance redaction. No duplicate research or live qualification.
- **Constraints and security cautions:** English repo notes, no `.secrets` read, no private images or model files, no global temp/cache, no mutation except this brief. Do not claim review of files not inspected.
- **What must not be repeated:** Qwen embedding v9, C06 paid calls, full Python/browser suite and prior audit conclusions unless verifying a changed path.

### Configuration impact

None; this is read-only QA. Audit the owners' changed operational settings and tests, but do not change runtime configuration in this task.

## Completion report

- **Work completed:** Independently inspected the uncommitted route/progression diff, named and legacy profiles, the managed and external editor callers, the durable candidate/store path, evidence loader, capability contract and focused tests. No runtime, test, secret, model, private image, GPU or cloud operation was performed.
- **Result and evidence:** No new P0/P1 defect was confirmed in the inspected slice. Two P2 configuration defects are listed below. The reviewed progression path checks authorization before support, persists zero-editor-call skips, pauses ambiguous/unsafe results, and requires explicit rejection after a retained visual failure. The local managed and external evidence paths fail closed on the tested identity mismatches. These are code-review conclusions, not live-route qualification.
- **Important changes and reasons:** This brief is the only file changed by this QA task. It records reproducible findings and keeps known release blockers separate from newly found defects.
- **Problems, risks and remaining work:** Fix the two P2 items and add failure tests at full `RuntimeSettings` validation. The pre-existing stale SDXL configuration hash still blocks durable SDXL composition, and private FLUX/Gemini durable routes, a dedicated three-route profile, external live identity, Windows/Ubuntu CI and live image/GPU evidence remain open. The PM's 2,207-test/85.06% Windows gate is inherited evidence; this QA did not rerun it.

### Ranked findings

| Priority | Finding and incorrect-state sequence | Evidence and required regression |
|---|---|---|
| P2 | Distinct route URLs can name the same endpoint. Configure two named managed routes with `http://127.0.0.1:8100/v1` and `http://127.0.0.1:8100/v1/`, and give each route the exact matching local URL. `RuntimeSettings` accepts both because it compares raw strings, while URL validation and the editor client normalize both to the same address. Both correction routes can target one server; a second managed runner cannot bind the occupied port. Compare normalized URL identities and reject a shared authority/endpoint at configuration time. | `config.py:2223-2253` compares raw `route.base_url`; `qwen_client.py:1238-1245` removes trailing slashes; `editor_client.py:91-102` stores the normalized URL. Add a full-profile alias-rejection test with distinct route IDs and URL spellings. |
| P2 | Duplicate nested managed service IDs pass profile validation and block both runners later. Starting from the two-route fixture, set both `editor.local_services[*].service.service_id` values to `sdxl-editor` while retaining distinct route keys/ports. `RuntimeSettings` checks route keys, endpoints and binding, but not uniqueness of nested service IDs. `serve_editor_service(..., service_id="sdxl-editor")` then finds two matches and raises before either service starts. Reject duplicate nested managed IDs during profile validation. | `config.py:1372-1380` validates only map keys; `config.py:2223-2253` does not compare nested IDs; `managed_service_server.py:99-106` detects ambiguity only at launch. Add a full-profile duplicate-ID failure test; `test_r1_local_routes.py` covers a unique second ID and an unknown ID, but not duplicates. |

### Verified boundaries and open limitations

- The production route executor's `supports()` checks the reviewed registry's authorization/capability binding (`correction_production.py:182-195`); it is not a request-specific capability probe. Contract preflight still runs before the editor call (`correction_pipeline.py:343-372`), and only its enumerated unsupported codes can advance automatically (`candidate_coordinator.py:922-931`). The new zero-call `supports() == False` path is exercised by test doubles, while the concrete production callback normally returns true after valid authorization. A live claim of capability-aware early selection would therefore need separate evidence.
- The coordinator writes artifact and candidate records separately (`candidate_coordinator.py:747-787`), then moves the cursor. An interruption between writes leaves an orphan final report; recovery pauses `CANDIDATE_RUNNING` rather than retrying the route (`correction_jobs.py:1047-1095`). This is a known durability limitation from the owner handoff, not a confirmed paid replay.
- External evidence is a pinned offline statement of capability and identity (`correction_production.py:596-632`); the remote server can change after composition. The client sends the reviewed capability and validates response request/capability IDs (`editor_client.py:269-336`), while a conforming project editor checks the full capability before compute (`editor_service.py:317-319`). No live remote service was available to verify its behavior.
- A managed SDXL capacity-one report is accepted by the route loader (`correction_production.py:583-592`) and downshifts the managed service to one request (`editor_service.py:405-411`); external capacity one is rejected explicitly. The owner tests inspect non-default client limits and named runner selection, but do not provide new physical overlap evidence.
- The persisted result summary serializes only typed `RawCandidateProvenance` fields (`candidate_coordinator.py:964-1003`, `editor_contracts.py:650-667`), including a bounded provider response ID and hashes; it does not store a provider body, URL, credential or generic call ledger reference. The owner handoff already marks the ledger reference as a separate contract change.
- The checked-in named-map examples show one private FLUX route and one external route (`configs/flux2-klein-native-mask.example.yaml`, `configs/external-editor.example.yaml`); the only two-managed-route configuration is the in-test fixture in `test_r1_local_routes.py:26-53`. The dedicated multi-route C06 profile is explicitly deferred in the owner handoff, so the full configuration/example release gate remains open even after the two P2 fixes.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No operational value changed by read-only QA | Not applicable | No runtime/profile edit | Not applicable | Not applicable | Read-only |

## Handoff

- **Current status:** Independent read-only QA complete for the current uncommitted named-route/progression diff; two P2 configuration findings remain open. No new P0/P1 was confirmed, and R1 is not ready for release.
- **What was already done:** Reviewed the two owner audits, actual changed code, callers, focused tests and profiles; documented URL-alias and duplicate-managed-ID failures above. The PM's earlier Windows 2,207-test/85.06% integration result was read as inherited evidence. This QA ran no Python suite, service or live provider.
- **What the next agent must do:** Normalize route endpoint identity and reject duplicate nested managed service IDs during full profile validation, with explicit failure tests. Recheck the owners' configuration audit, then continue the separately tracked SDXL evidence refresh, private FLUX/Gemini route work, cross-platform CI and live gates under their own authorization/evidence boundaries.
- **What must not be repeated:** Do not rerun Qwen embedding v9, C06 paid calls or the full local suite merely to address these static findings; do not promote private FLUX or stale SDXL evidence into a production capability.
