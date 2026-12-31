> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 FLUX Reference-Enabled Base-Capability Qualification Bridge

## Task brief

- **Task name:** R1-FLUX-REFERENCE-QUALIFICATION-BRIDGE.
- **Responsible role:** AI Engineer; PM approved the reproduced shared-module scope on 2026-09-23 and owns independent acceptance/Git delivery.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol.
- **Reasoning effort and reason:** High; the qualification-only capacity-one capability and reference-enabled service profile intentionally have different authority.
- **Objective:** Let the n=0 in-process two-caller qualification run under the exact reference-enabled private R1 FLUX profile while retaining the normal private service's exact reference-capability gate.
- **Current status:** Qualification-only bridge implemented and CPU tested; fresh in-process service report passed. Normal private service retains exact reference-capability enforcement. This n=0 result does not prove reference-bearing service execution.
- **What was already done:** The base runner and validator are current. The service runner supplies a private, capacity-one, no-reference base capability to prove two n=0 callers. The R1 local profile enables references and has a different worker-frame budget than the historical standalone profile.
- **Scope and affected files:** Narrow change to `src/image_correction/editor_service.py`; regression in `tests/unit/test_flux2_service_concurrency_smoke.py`; this brief and planning/audit notes. Do not modify FLUX backend, report schema, production route or HTTP runner.
- **Expected output:** A qualification-only service can execute the existing two n=0 callers under a reference-enabled FLUX profile. A normal service still rejects the base capability and requires the exact private reference-experiment capability. Real reference-bearing HTTP work remains a separate gate.
- **Acceptance criteria:** Private backend/provider/base capability ID/no-reference count, one-worker/two-caller qualification and hard limit <=3 are checked before allowing the bridge. Normal construction and mismatched/over-limit authority still fail. CPU regression exercises non-default hard=2 and hard=4 failure. Fresh live service report binds the actual reference-enabled R1 service config.
- **Constraints and security cautions:** No model download, cloud, secret, source-pixel patch or GPU operation during code edit/tests. Historical failed report remains untouched. Any source edit stales previous service/HTTP evidence; regenerate only after CPU review.
- **What must not be repeated:** Do not widen normal service authority or portray n=0 qualification as reference-bearing concurrency evidence.

### Configuration impact

No new setting or default. `src/image_correction/config.py` remains the validated schema source; `configs/r1-private-flux-evaluation.example.yaml` is the profile. The change consumes existing `editor.local_services.flux2-klein.reference_evaluation_enabled`, `reference_hard_limit`, worker/batch/concurrency settings through `EditorServiceConfig` and the existing capability identity. Profile values remain hard=3, one worker, two callers/batch, unload on idle; a CPU regression overrides hard=2 and rejects hard=4. Existing model paths/format, GPU0, BF16, geometry, inference, RAM/VRAM, queue, deadlines, cache/temp/output and lifecycle settings remain as specified in [R1-FLUX-REFRESH-LIVE](R1_FLUX_REFRESH_LIVE_TASK.md) and are not changed by this bridge. Qualification-only status and the private base capability ID are safety/artifact-bound, not user deployment choices.

## Implementation plan

1. In `EditorManagedService.__init__`, admit the private no-reference base capability under `reference_evaluation_enabled` only when `_concurrency_qualification` is true and its exact private identity, zero references and qualified hard limit are present. Keep the normal exact reference-capability predicate intact.
2. Add a CPU test that constructs and exercises the n=0 two-caller qualification with hard=2, rejects the same base capability through normal construction and rejects hard=4 even in qualification mode.
3. Run focused service/FLUX reference tests, static checks and the relevant configuration failure tests. Re-run the fresh in-process GPU qualification only after these gates pass.

## Completion report

- **Work completed:** Added qualification-only base-capability bridge and regression with non-default hard=2, normal-construction rejection and hard=4 rejection.
- **Result and evidence:** Fresh `runs/r1-flux-refresh-service-v2/flux2-private-service-concurrency.json`, SHA-256 `639440ee315eaacd9ad6828041726dd0f901aaadfa56021d9616c3f3c0b821d8`, verified two n=0 callers in one compatible batch, worker teardown and resource return.
- **Important changes and reasons:** The base qualification capability is intentionally no-reference; only the explicitly marked n=0 qualification constructor accepts it when the private identity and bounded profile match. Normal serving does not.
- **Problems, risks and remaining work:** Reference-bearing HTTP capacity remains unqualified. Shared Windows atomic process ownership is under PM coordination; any source dependency change may stale this service report and must be revalidated before further use.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Reference experiment enablement | `editor.local_services.flux2-klein.reference_evaluation_enabled` | Existing `LocalEditorSettings`/`EditorServiceConfig`; bridge only for `_concurrency_qualification` | R1 private FLUX profile `true` | `test_flux2_service_concurrency_smoke.py`: reference-enabled qualification passes; normal construction rejects same base capability | Configurable; qualification flag safety-bound |
| Extra reference hard limit | `editor.local_services.flux2-klein.reference_hard_limit` | Existing schema; bridge additionally requires <=3 private experimental ceiling | R1 private FLUX profile `3` | Same regression uses non-default hard=2 and rejects hard=4 | Configurable; currently approved private ceiling safety-bound |
| Qualification authority/capacity | Existing capability ID, provider/backend, `max_gpu_workers`, `max_batch_size`, `max_concurrent_requests` | Private base capability plus existing constructor two-caller/one-worker checks; no normal promotion | R1 private FLUX profile one worker/two callers | Fake-backend two-caller regression, mismatch/normal-construction rejection and fresh live service report | Artifact-bound capability; capacity configurable |

## Handoff

- **Current status:** Bridge and in-process n=0 live gate passed; reference-bearing HTTP and reusable Windows lifecycle safety remain open.
- **What was already done:** Fresh base and service evidence with CPU regressions; normal construction still rejects no-reference authority.
- **What the next agent must do:** PM confirms source-digest currentness after the shared ownership patch and refreshes any stale layer before HTTP n>0 testing.
- **What must not be repeated:** No historical report/hash reuse, n=0-to-n>0 inference or authority widening.
