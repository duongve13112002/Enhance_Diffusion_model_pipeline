> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 FLUX Named-Route Evidence Validation

## Task brief

- **Task name:** R1-FLUX-NAMED-ROUTE-EVIDENCE.
- **Responsible role:** AI Engineer; PM approved the reproduced narrow fix on 2026-09-23 and owns independent review/Git delivery.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol.
- **Reasoning effort and reason:** High; named service identity, evidence path ownership and report currentness must survive route-local projection.
- **Objective:** Make the private FLUX binding validator use the selected named local service when a two-route R1 profile is passed directly by the HTTP qualification CLI.
- **Current status:** Named-route projection, Windows venv-wrapper parent validation and same-mask invariant are implemented and CPU tested. HTTP v4 passed two real n=0 multipart callers with teardown, but independent QA found a broader pre-Job Windows launch race and a missing n=0 provenance empty-reference assertion. These are release blockers; v4 becomes stale after their source fixes.
- **What was already done:** `serve_editor_service` and durable correction composition already project the named local service before their private binding call. The standalone private HTTP runner does not.
- **Scope and affected files:** Narrow validation projection in `src/image_correction/private_flux_evaluation.py` and the remaining base-validator call, Windows child-launch parent check and same-mask report invariant in `src/image_correction/flux2_private_http.py`; focused regressions in `tests/unit/test_private_flux_evaluation.py` and `tests/unit/test_flux2_private_http.py`; this task brief and implementation plan. Do not edit base/service runner, backend, HTTP report schema fields or normal SDXL/external route handling.
- **Expected output:** The loader verifies the exact named FLUX base/service reports using a projected validator view, while `_verified_evidence` still reads and hash-checks paths from the original resolved named route. Wrong route and stale reports reject before GPU compute.
- **Acceptance criteria:** Direct R1 named-route binding and CLI HTTP path reach owned server launch under test doubles; wrong route and stale evidence fail; existing already-projected caller remains valid. The Windows venv wrapper and real interpreter are in the exact parent-owned Job, and a foreign server PID is rejected before any HTTP edit call. Linux parent-death behavior stays unchanged. Same approved mask bytes are allowed for two distinct callers; one shared source, per-caller exact base-mask bindings, overlapping intervals, one two-item batch and separate raw outputs stay mandatory. Base/service report hashes and implementation digests stay current, while the future HTTP implementation hash includes this fix.
- **Constraints and security cautions:** CPU-only edit/tests, project `.venv`, no secret reads, cloud calls, model downloads or GPU work until focused gates pass. Do not weaken immutable evidence or production eligibility policy.
- **What must not be repeated:** Do not change `editor.local` in the R1 profile from SDXL to FLUX, silently fall back to another route or use historical stale reports.

### Configuration impact

No new setting/default. `src/image_correction/config.py` remains the source for validated `editor.local_services[route_id]` and `editor.services[route_id]`. `configs/r1-private-flux-evaluation.example.yaml` keeps `editor.local` as SDXL and names the FLUX GGUF package under `editor.local_services.flux2-klein`; its base/service report paths and SHA-256 values point to fresh project-local `runs/` reports. The projection is a validation view of this existing route selection, not a new operational choice. Model identity, component paths, endpoint, GPU0/worker/batch, RAM/VRAM, geometry/inference, deadlines, cache/temp/output and lifecycle remain the selected named profile. Tests must cover non-default named-route selection and wrong/missing route or stale hash. Stable path-key and route identity checks are protocol/safety-bound.

## Implementation plan

1. Keep route and named local policy checks plus `_verified_evidence(resolved, ...)` against the original resolved object.
2. Build a `resolve_runtime_settings` view with only `editor.local` set to the selected, already-validated named FLUX local settings before calling the two existing binding report validators and the HTTP runner's additional base validator. Keep the original route ID, managed service ID, endpoint, evidence paths/hashes and identity computation.
3. On Windows only, drop the incorrect direct `os.getppid()==runner_pid` condition; retain a positive `--parent-pid` check. The parent runner must still prove the real server PID belongs to its exact kill-on-close Windows Job before sending any HTTP edit request. Keep Linux `establish_linux_parent_death` unchanged.
4. Amend only `PrivateFluxHttpReport`'s mask-uniqueness invariant; two independent callers may use the same approved mask. Preserve distinct IDs, overlapping intervals, exact batch, one source and separate raw outputs. The live validator still compares each caller mask hash to the corresponding frozen base case.
5. Add focused CPU tests for direct two-route success, wrong route, stale evidence and the CLI path through owned-server launch with a test double. Add a no-model Windows venv-wrapper/real-child Job test and assert foreign PID never reaches `_exercise_http_callers`. Test same-mask acceptance and wrong source, non-overlap and per-caller mask mismatch rejection. Run strict type/lint and current-report validation. Then proceed to one fresh HTTP live run if base/service hashes are still current.

## Completion report

- **Work completed:** Projected selected named FLUX local settings for exact base/service validators, kept original route-owned evidence paths, corrected Windows child PID topology check and allowed equal approved masks for distinct callers. Added named-route/wrong-route/stale-evidence, CLI launch-boundary, Windows wrapper/foreign PID and mask-binding regressions.
- **Result and evidence:** `runs/r1-flux-refresh-http-v4/flux2-private-http-qualification.json`, SHA-256 `dd0792a73b5281f971beef443ae2236eaf2d2705280795b042d51aca113cb8c7`, measured two n=0 HTTP callers in one batch, separate raw candidates/provenances, peak GPU 4084 MiB, peak process RSS 15,538,188,288 bytes, GPU 0 MiB after, process tree reaped. Current validator accepted v4 before later safety edits. Failed attempts v1-v3 remain negative evidence.
- **Important changes and reasons:** The global `editor.local` is intentionally SDXL; direct CLI must validate the named FLUX route without changing route identity. Windows venv proxy creates a real interpreter child, so direct PPID equality is invalid; exact Job membership of the real server PID is required. Equal masks do not negate independent caller IDs, intervals, outputs or per-caller frozen-mask bindings.
- **Problems, risks and remaining work:** QA identified the Popen-before-Job assignment race shared by six Windows sites; a no-model forced-failure sample proved child starts before assignment but its observed cleanup reaped both, which is insufficient to certify race freedom. PM is coordinating reusable atomic launch. HTTP validator must additionally require `RawCandidateProvenance.reference_inputs == ()` for n=0 and tamper test. Both changes alter implementation SHA; refresh HTTP only after shared fix and CPU tests. No n>0 API claim.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Named local service selection | `editor.local_services[route_id]`, `editor.services[route_id]` | Existing exact route/package/managed-local/endpoint checks; projected view only for base/service validators | R1 two-route profile selects `flux2-klein` while global local is SDXL | Direct named-route success and wrong-route failure in `test_private_flux_evaluation.py` | Configurable route ID; exact private mapping artifact/safety-bound |
| Base and service evidence path/hash | `editor.local_services.flux2-klein.service.capability_evidence_*` and `.concurrency_evidence_*` | `_verified_evidence` keeps original named path/digest; validators use selected model settings | R1 refreshed private profile | Current report success and stale-hash failure in binding regressions | Configurable evidence identity |
| HTTP runner direct base validation | Same named route and base evidence path | Selected-local view is used for repeated base validator before server launch | R1 refreshed private profile | CLI test double reached server-launch boundary; wrong-route/stale evidence reject | Configurable route; repeated validation safety-bound |
| Windows child parent/Job ownership | Existing runner `--parent-pid`, owned `WindowsJob` and `service-info.server_pid` | Child accepts positive runner PID despite venv wrapper; runner requires real server PID in exact assigned Job before edit calls | R1 private Windows GPU profile | No-model wrapper/real-child Job test and fake foreign PID rejection passed; separate pre-Job race remains open | Windows process-ownership safety-bound; no deployment default |
| Same approved masks across independent HTTP callers | Base qualification's `mask-batch_a.png`/`mask-batch_b.png` plus `PrivateFluxHttpReport` and per-caller base binding | Equal mask bytes allowed; each input SHA must still equal frozen base case; caller IDs, overlap, batch and raw artifacts remain distinct | R1 refreshed base and HTTP profiles | Same-mask valid, per-caller tamper, non-overlap and source mismatch regressions passed | Mask identity artifact-bound; independence protocol-bound |
| Endpoint/GPU/inference/resource/lifecycle closure | Existing selected `LocalEditorSettings` and `paths.*` | Existing schema and report validators; no value changed | R1 private FLUX profile | Existing override/failure tests plus v4 live measured envelope and teardown | Configurable; pinned model identity artifact-bound |

## Handoff

- **Current status:** HTTP n=0 v4 measured but release-paused on shared atomic Windows launch and n=0 provenance invariant; n>0 not run.
- **What was already done:** Fresh base/in-process/v4 evidence, named-route and same-mask fixes, focused regressions and teardown.
- **What the next agent must do:** Implement shared atomic launch, add P2 provenance invariant/test, recompute digest currentness and refresh affected live layers before n>0 HTTP probe.
- **What must not be repeated:** No stale report reuse, route fallback, CPU/direct-backend proof as HTTP proof or normal production promotion.
