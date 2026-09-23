# R1 Private FLUX Evaluation Service (Queued)

> [!IMPORTANT]
> Implement only a real, explicitly private evaluation service. Existing FLUX mask/concurrency reports are not a normal production capability. Do not bypass the missing-license guard outside this exact user-authorized private path, and do not claim Sprint 5 release from a private candidate.

## Task brief

- **Task name:** R1-Private-FLUX durable evaluation-only FLUX.2 Klein route.
- **Responsible role:** AI Engineer / Developer, followed by independent QA.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol.
- **Reasoning effort and reason:** High; immutable two-report qualification, private license boundary, real model lifecycle, micro-batching and durable route identity intersect.
- **Objective:** Make the user-approved FLUX.2 Klein GGUF native-mask editor runnable as a *private evaluation-only* named `project_editor_v1` service and durable correction candidate, without minting normal production eligibility, exact-pixel preservation or a success-shaped mock.
- **Current status:** The [route audit](R1_ROUTE_REACHABILITY_AUDIT_TASK.md) and [named-route handoff](R1_LOCAL_EDITOR_ROUTES_TASK.md) prove that the current standalone private qualification path does not issue a durable service capability. Composition now fails closed with a precise FLUX boundary error. Existing private live mask and two-caller reports need fresh exact validation before reuse; their existence is not release qualification.
- **What was already done:** The real FLUX backend, architecture-component GGUF loader, private qualification, two-caller service microbatch reports, resource envelope and managed editor service exist as components. The named route map, exact endpoint/client binding and service-ID dispatch have a separate CPU-tested implementation. No new GPU run occurred in the named-route slice.
- **Scope and affected files:** Inspect `flux2_editor.py`, private mask/service qualification validators, `editor_service.py`, `managed_service_server.py`, `correction_production.py`, `config.py`, CLI, exact profiles and tests. After confirming a safe design and amending Configuration impact, implement a distinct private-evaluation service/capability path and local route binding. Do not touch Gemini/cloud progression. The PM owns final C06 profile approval and live call scheduling.
- **Expected output:** A real service that serves the pinned FLUX package only under explicit private evaluation policy; exact hash-bound base and independent two-caller report validation; capability/provider/runtime/route identity checked end-to-end; two independent requests overlap or microbatch under bounded resources; model/worker/GPU unload on drain and failure. The durable correction route can execute and retain a raw candidate in CPU contract tests, but remains evaluation-only and human-review gated. A live gate must use actual model/artifacts later and report its result separately.
- **Acceptance criteria:** Missing/stale/mismatched report, package closure, license policy, model revision, endpoint, mask convention, capacity or resource limit fails before compute. A private route cannot be selected in automatic production acceptance or presented through normal production discovery. No external route can impersonate the private provider. CPU tests cover cancellation, restart, concurrent callers, multi-GPU scheduler topology simulation, raw candidate provenance and cleanup. Real Windows/RTX live qualification later demonstrates actual FLUX inference, two-call non-sequential execution and full VRAM/RAM/process teardown; Linux/H200 remains separate if unavailable. No legacy report hash is edited to force a pass.
- **Constraints and security cautions:** No `.secrets` inspection, arbitrary model download, global caches or hidden GPU residency. Use project `.venv`, project-local artifacts, pinned package and explicit download policy. No paid Gemini call. Do not falsely treat private WeeLLM code or community weights as production-licensed.
- **What must not be repeated:** Previous failed C06 image/call, Qwen embedding v9, frontend tests and earlier private reports as if they were new current evidence.

### Configuration impact

Pre-edit inventory, to be tightened after source inspection: `src/image_correction/config.py` is the schema source. The private service must bind `editor.services[flux-route]` evaluation-only/protocol/backend/model/resource domain, `editor.local_services[flux-route]` package identity (family/variant/task/format/quantization/revisions), project-local component/manifest paths, base and independent service-concurrency report paths/hashes, endpoint/service ID, device/GPU IDs/count/workers, dtype, RAM/VRAM admission, geometry, steps/guidance/strength/seed, batch/window/queue/concurrency, deadlines, response budgets, cache/temp/output directories and unload-on-idle policy. Use `configs/flux2-klein-native-mask.example.yaml` plus a dedicated reviewed C06 evaluation profile. If an explicit `private_evaluation_enabled` selector or report schema path is needed, add it to validated config and examples with a non-default override/failure test; never infer authorization from `backend` alone. Preserve legacy SDXL/external behavior and prohibit production eligibility for this exact private provider/runtime. Every changed operational field must be consumed, validated, exampled and audited row by row; stable protocol/artifact/safety constants must be classified.

## Completion report

- **Work completed:** Queued; no runtime edit in this brief.
- **Result and evidence:** Not run.
- **Important changes and reasons:** None yet.
- **Problems, risks and remaining work:** Private license, evidence and real concurrency gates remain open.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Pending implementation | Pending | Pending | Pending | Pending | Pending |

## Handoff

- **Current status:** Queued behind fresh Windows/Ubuntu CI of the named-route baseline; independent QA completed and its two P2 config findings were fixed locally.
- **What was already done:** Source-backed blocker and pre-edit configuration inventory are recorded.
- **What the next agent must do:** Inspect actual private qualification and service code, amend Configuration impact, implement the distinct evaluation-only path, test and return the complete audit. If safe legal/runtime execution is impossible, report the exact blocker without a fake capability.
- **What must not be repeated:** No old cloud/model gate or production-capability promotion.
