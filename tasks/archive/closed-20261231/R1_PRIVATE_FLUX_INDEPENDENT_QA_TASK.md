> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Private FLUX Evaluation Route: Independent QA

> [!IMPORTANT]
> This is a read-only review assignment. Component/private reports are not evidence that the newly exposed HTTP route or a production release is qualified. Report findings before the PM authorizes live GPU work.

## Task brief

- **Task name:** R1-Private-FLUX independent route and evidence review.
- **Responsible role:** Independent QA / AI Engineer; not the implementation owner.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol.
- **Reasoning effort and reason:** High; private-license isolation, two-report freshness, endpoint identity, concurrent execution and teardown require cross-module adversarial review.
- **Objective:** Review the completed private FLUX evaluation-only route for incorrect authorization, false capability claims, evidence substitution, concurrency or lifecycle defects before any live inference.
- **Current status:** Independent CPU/code review completed after the private FLUX owner handoff. One P2 correction-admission finding remains open; historical reports are stale and the new HTTP path has no live qualification.
- **What was already done:** Named local/external editor routing and candidate progression were integrated and independently reviewed. Existing private native-mask and two-caller component reports predate the new route and are not an HTTP service-path certificate.
- **Scope and affected files:** Read `tasks/R1_PRIVATE_FLUX_EVAL_TASK.md`, the owner's final diff, `config.py`, `private_flux_evaluation.py`, `correction_production.py`, `editor_service.py`, `managed_service_server.py`, the private smoke validators, profile, candidate policy, focused tests and audit. Run bounded CPU tests only if needed to reproduce a finding. No runtime source or configuration edits in this assignment.
- **Expected output:** Prioritized P0-P2 findings with reproducible code paths/tests or an explicit no-confirmed-P0-P2 report, plus a four-part handoff. Identify any missing live gate separately from CPU defects.
- **Acceptance criteria:** Check exact package/wire model identity, pinned artifact closure, two distinct hash-bound current `private_gpu_live` reports, config/implementation freshness, local-only/evaluation-only/license acknowledgement, normal production and external impersonation rejection, immutable raw output/provenance, no automatic acceptance, two-caller overlap or microbatch claim, one-versus-multi-GPU topology, cancellation/restart/drain/teardown, path containment and each configuration audit row. In particular, verify that the old in-process service report is not presented as proof of the new two-HTTP-caller path.
- **Constraints and security cautions:** Do not open `.secrets`, inspect private image payloads, download models, start a GPU service, invoke paid providers or mutate reports. Use the project `.venv` and project-local temp/cache for any bounded CPU repro. Do not alter owner files while reviewing.
- **What must not be repeated:** Qwen embedding v9, the earlier C06 paid/model calls, the already green full CI baseline, or old private reports as fresh service-path evidence.

### Configuration impact

None: this assignment is read-only QA. Review the owner's schema, `configs/flux2-klein-native-mask.example.yaml`, dedicated C06 profile and row-by-row audit for model/provider/path/device/resource/concurrency/inference/timeout/lifecycle fields; any missing override/failure evidence is a finding, not a QA-side runtime edit.

## Completion report

- **Work completed:** Inspected the owner handoff and diff, the private binding, route/server/candidate code, report validators, FLUX guard, examples and configuration audit. Independently ran the focused CPU test module through the project `.venv` with project-local temporary directories: `9 passed in 1.82s`. No GPU, model, paid service, secret, weight or private image was opened.
- **Result and evidence:** One confirmed P2 finding below. The route selectors are default-deny; ordinary production FLUX and external-provider impersonation are rejected. Both report types must be `private_gpu_live`, are SHA-bound to distinct project-local report files, and current package/component artifacts and prior in-process service implementation are checked before service construction. `EditorManagedService` uses two-request micro-batching and unloads its registry on drain/close in the synthetic CPU test; that test is not a live HTTP or GPU qualification. Private candidates cannot complete production review, even on human acceptance. No other P0-P2 defect was confirmed in this bounded review.
- **Important changes and reasons:** Only this QA handoff was updated; owner runtime/configuration files were not modified.
- **Problems, risks and remaining work:** The historical in-process service report is stale because `editor_service.py` changed. Its replacement will still certify only that in-process path. Fresh native-mask and two-caller reports, a distinct two-HTTP-caller service test, process/RAM/VRAM teardown, Windows quality review and Linux/H200/multi-GPU gates remain unrun.

### Finding P2: durable correction can run before the HTTP service path is qualified

`load_private_flux_evaluation_binding()` in `src/image_correction/private_flux_evaluation.py` checks the base native-mask and in-process concurrency reports. `serve_editor_service()` uses that loader to launch the new ASGI endpoint, which is necessary to conduct the HTTP qualification. However, `_load_route_capabilities()` in `src/image_correction/correction_production.py` uses the same two-report loader, and `correction_production_from_settings()` immediately registers its FLUX callback. No third HTTP-path report or completed gate is required there. Once the two old-style reports are refreshed, a reviewed C06 authorization can therefore reach the new HTTP endpoint before the planned independent two-HTTP-caller test. The focused `test_private_route_stays_out_of_automatic_acceptance` also demonstrates that dual-report binding is sufficient for correction capability loading; it does not simulate HTTP qualification. This is evaluation-only and human-review-gated, so it is P2 rather than a production auto-acceptance failure.

The current in-process report's `_service_implementation_sha256()` hashes `editor_service.py` and worker files, but not the newly introduced `private_flux_evaluation.py`, `managed_service_server.py` or the ASGI handler's wire behavior. That is appropriate for its historical scope and must not be presented as HTTP-currentness evidence. The HTTP live gate is explicitly pending in the owner handoff, so the absence of a live result itself is not a defect. The defect is that correction admission does not enforce that pending gate. Keep service startup available for qualification, then require a separate immutable, current, route/endpoint/implementation-bound two-HTTP-caller report before correction composition admits the FLUX route; add a failure test for missing/stale HTTP evidence and a positive synthetic contract test. Do not retrofit the old in-process report into an HTTP certificate.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No QA-side runtime value changes | Not applicable: read-only QA | Owner schema and row-by-row audit inspected | Standalone and R1 two-route FLUX profiles inspected | Private selector, capacity, transport and lifecycle tests reviewed; focused QA module 9/9 passed | Not applicable |

## Handoff

- **Current status:** Independent QA complete with one P2 correction-admission defect; private FLUX remains evaluation-only and unqualified over live HTTP.
- **What was already done:** Reviewed the owner diff, safety/identity/report/concurrency paths and audit; reran nine focused CPU tests; recorded the exact correction-admission gap above.
- **What the next agent must do:** Add a distinct HTTP-path qualification gate for correction only, test missing/stale/current evidence, obtain fresh Windows/RTX base and in-process reports, conduct two real HTTP calls and teardown, then consider a durable C06 evaluation candidate.
- **What must not be repeated:** Do not claim the in-process report certifies ASGI, reuse historical hashes, run paid/model work during the CPU fix, promote private FLUX to production or claim pixel-exact behavior.
