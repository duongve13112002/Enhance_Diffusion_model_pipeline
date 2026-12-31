> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Current Private FLUX Base, Service and HTTP Live Evidence

## Task brief

- **Task name:** R1-FLUX-REFRESH-LIVE.
- **Responsible role:** AI Engineer; PM owns central state, final quality review and Git delivery.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol.
- **Reasoning effort and reason:** High; three immutable evidence layers depend on exact code, configuration, process ownership and GPU teardown.
- **Objective:** Refresh the private FLUX.2 Klein native-mask base, in-process two-caller service and real two-caller HTTP evidence against the current Windows RTX 5070 runtime.
- **Current status:** Fresh base, in-process service and two-caller n=0 HTTP reports were measured on Windows RTX 5070, with raw output and teardown. The HTTP report is factual but release acceptance is paused: independent QA found a Windows process-creation ownership gap and a n=0 provenance validation omission. No n>0 HTTP GPU probe has run. Source changes for the safety fixes will make the current HTTP implementation digest stale; refresh only after the shared lifecycle fix and regressions pass.
- **What was already done:** The bounded offline runners, private policy, report validators and project-local model artifacts are implemented. Windows/Ubuntu CPU CI passed at `193f46b`.
- **Scope and affected files:** Existing `configs/r1-private-flux-evaluation.example.yaml` evidence paths/hashes and HTTP output directory, fresh ignored `runs/` evidence, and this handoff. No runtime source edits unless a reproduced defect receives a separate pre-edit Configuration impact and PM review.
- **Expected output:** Three fresh hash-bound reports, raw candidates, observed two independent reference-free HTTP callers in one real service batch, measured RAM/VRAM and complete server/worker teardown, or a precise failed gate. A separately labeled n=1/n=2 HTTP trial must test actual reference consumption and positive-reference concurrency/capacity without representing the reference-free qualification as reference-service proof.
- **Acceptance criteria:** Exact pinned local artifacts, fresh base five-case and service two-caller reports, exact selected route, real multipart HTTP requests, model identity/provenance/canvas checks, wrong-capability rejection, one observed two-request batch, no stale report, and post-run resource return. Keep the route evaluation-only and production-ineligible.
- **Constraints and security cautions:** Use project `.venv`, cache/temp/output paths and offline acquisition policy. No cloud, secret inspection, model download, source-pixel patch, shared-GPU heavy process, unbounded retry or unsupported topology. Stop when the resource envelope rejects.
- **What must not be repeated:** Do not treat the direct A/B/A+B reference probe as service or quality certification, or reuse historical reports as current evidence.

### Configuration impact

`src/image_correction/config.py` is the schema source. `configs/r1-private-flux-evaluation.example.yaml` selects `editor.local_services.flux2-klein` and `editor.services.flux2-klein`: exact model family/variant/task/GGUF package, pinned component paths and revisions, GPU 0, BF16, one worker, two callers/batch, bounded queue, source geometry, steps/guidance/strength, offline policy, 6 GiB requested VRAM with 1 GiB reserve, 16 GiB process RAM, request/startup/teardown deadlines and unload on drain. `paths.*` owns project-local model/cache/temp/output directories. The run will change only the base/service report paths and SHA-256 values, and the HTTP output directory to a fresh project-local `runs/` location. The HTTP report path/hash remains null until the live gate passes. No new operational defaults or source literals are planned. The standalone FLUX profile can supply the base probe; the in-process service must use a route-projected R1 local profile so its report binds the exact R1 worker frame and service configuration.

## Execution plan

1. Check `.venv` isolation, exact config and artifact closure, available host/GPU resources, idle GPU and loopback port. Do not inspect credential contents.
2. Run the existing base five-case private qualification into a fresh `runs/` directory. Validate its current implementation/config digest and cleanup before the next stage.
3. Run the existing in-process two-caller service qualification against that base, using the R1 FLUX route local settings. Require real overlapping callers, one two-item batch, raw candidates and idle cleanup.
4. Bind the new base/service report paths and digests to the R1 profile. Run the owned real HTTP qualification from that exact profile. It launches and reaps its own server and workers, sends two multipart calls, records raw candidates and publishes only after GPU and process return.
5. With the qualified service, perform a separate bounded and clearly labeled HTTP probe for one then two extra references using the v3 test-owned alpine images. Submit real multipart payloads and preserve raw response hashes/provenance. Check overlapping positive-reference calls for measured overlap, microbatch or explicit capacity/backpressure; do not infer this from the reference-free HTTP report. If resource admission remains safe, test three distinct extra references separately and report its measured result without promoting the provisional configured hard limit to a documented model maximum.
6. Validate all report files and digest currentness, inspect raw images for visible failures, complete the configuration audit and hand off to PM. A passing transport gate does not grant production rights, preservation quality or `pixel_exact`.

## Completion report

- **Work completed:** Base five-case, in-process two-caller and real n=0 multipart HTTP runs completed. Exact selected route validation and Windows venv launcher topology defects were fixed under separate task briefs. A bounded n>0 probe was drafted under ignored `runs/` but deliberately not launched after the QA stop.
- **Result and evidence:** Base `runs/r1-flux-refresh-base-v1/flux2-private-qualification.json` SHA-256 `a32550e6d932bf3c808d9fe1f235f5580d17366863fc5ee2aeb4ef145cbe4b1d`; service `runs/r1-flux-refresh-service-v2/flux2-private-service-concurrency.json` SHA-256 `639440ee315eaacd9ad6828041726dd0f901aaadfa56021d9616c3f3c0b821d8`; HTTP n=0 `runs/r1-flux-refresh-http-v4/flux2-private-http-qualification.json` SHA-256 `dd0792a73b5281f971beef443ae2236eaf2d2705280795b042d51aca113cb8c7`. The HTTP report observed two distinct callers in one batch, peak board use 4084 MiB, peak process-tree RSS 15,538,188,288 bytes, board use 0 MiB after and reaped tree. It remains private/evaluation-only, not a reference-bearing service or quality proof.
- **Important changes and reasons:** The R1 example binds fresh exact paths/digests. Two pre-edit Configuration impact briefs cover the narrow service qualification bridge and named-route/Windows wrapper fixes. The real n=0 masks are intentionally equal; the report invariant now checks each caller against its frozen base mask instead of assuming mask inequality.
- **Problems, risks and remaining work:** QA identified a possible execution window between Windows `Popen` and Job assignment at multiple services; no-model reproduction proved the real venv child can start before assignment, although a single forced-failure cleanup sample reaped both wrapper and child. This does not establish race safety. Windows ownership needs a reusable atomic launch fix, and the HTTP validator needs to assert `reference_inputs == ()` for n=0 provenance. Both source changes invalidate current HTTP implementation digest; n>0 live calls remain paused until safe ownership is proven and PM approves restart.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Base report identity | `editor.local_services.flux2-klein.service.capability_evidence_path/sha256` | Paired project-local file and digest; base validator accepted fresh report | R1 private FLUX profile | Fresh R1 path/hash success and stale-hash negative in binding tests | Configurable evidence identity |
| In-process service identity | `editor.local_services.flux2-klein.service.concurrency_evidence_path/sha256` | Paired distinct file and digest; service validator accepted fresh report | R1 private FLUX profile | Fresh R1 path/hash success and stale-hash negative in binding tests | Configurable evidence identity |
| HTTP output and evidence identity | `editor.services.flux2-klein.http_qualification.output_directory`, `private_http_evidence_path/sha256` | Fresh `runs/` v4 location and exact digest; current validator accepted before future safety edits | R1 private FLUX profile | Non-default v4 output/live validation; missing/stale report rejection tests; must refresh after source fix | Configurable; absent pair fails closed |
| Model, device, quality, resource, concurrency and lifecycle values | Existing named FLUX local service plus `paths.*` and offline `model_setup` | Validated schema, exact artifact manifests, resource envelope and live runner | R1 private FLUX profile | Existing override/failure tests in bridge/named-route tasks; v4 measured peak and teardown | Configurable, pinned identities artifact-bound |

## Handoff

- **Current status:** Three n=0 live layers measured, but release-paused on shared Windows atomic launch and missing n=0 reference-provenance invariant; n>0 HTTP not run.
- **What was already done:** Fresh base/service/v4 HTTP runs, bounded resource/teardown evidence, current binding validation, focused CPU/static regressions, and ignored diagnostic script draft.
- **What the next agent must do:** PM coordinates reusable launcher fix; then add HTTP n=0 empty-reference provenance regression, check every implementation digest, refresh stale live reports and only then run bounded n>0 HTTP/visual trial.
- **What must not be repeated:** No report promotion from CPU, direct backend, stale hash, n=0 service calls or visual output alone. Do not re-run GPU until ownership safety is proven.
