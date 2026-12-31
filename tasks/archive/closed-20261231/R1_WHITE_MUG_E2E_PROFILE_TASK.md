> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 test-owned white-mug E2E profile

## Task brief

- **Task name:** R1-WHITE-MUG-E2E-PROFILE.
- **Responsible role:** PM / configuration owner.
- **Task difficulty and assigned model:** Small bounded profile/documentation work; PM direct.
- **Reasoning effort and reason:** Medium; the profile must bind fresh real SDXL evidence without changing development defaults.
- **Objective:** Select a separate semantic, SDXL-only correction profile for the new test-owned E2E case, using the newly verified base and two-caller service reports.
- **Current status:** `TESTING`; profile and real route composition load pass, but no durable correction request has been dispatched yet.
- **What was already done:** The 1536x1024 test-owned source and exact generation/target prompts are retained under ignored `runs/e2e-white-mug-20260923/`. Real SDXL base qualification passed five cases; service qualification passed two overlapping callers; each stopped and board VRAM returned to 0 MiB.
- **Scope and affected files:** New `configs/r1-white-mug-e2e.example.yaml`; correction of the existing SDXL model-identity contradiction in `src/image_correction/config.py`, `correction_production.py`, the five affected profiles and focused tests; this task, status and E2E evidence. No new model/provider.
- **Expected output:** Validated profile with semantic same-canvas policy, explicit SDXL-only candidate order and source/config-bound current evidence paths/hashes; all other settings preserved from the reviewed `configs/dev.yaml` unless declared below.
- **Acceptance criteria:** `doctor` and `load_runtime_settings` pass; `load_sdxl_editor_capabilities` validates both freshly captured reports; a tampered report hash or unsupported route fails; profile does not enable Gemini fallback or spend a cloud call. Re-run profile checks after any operational change.
- **Constraints and security cautions:** Both reports are machine/test-owned ignored artifacts, so this example is not a portable production profile. It must fail clearly on another host until that host qualifies its own evidence. Do not edit `configs/dev.yaml`, read credentials, copy private images into Git or advertise Qwen-Image-2.1.
- **What must not be repeated:** Do not relabel old SDXL/FLUX reports or a five-case backend smoke as full durable E2E. Do not use source-generation and correction target prompts as though they were identical.

### Configuration impact

Source of truth: `src/image_correction/config.py` validated `RuntimeSettings`, `src/image_correction/local_editor.py` approved artifact `SDXL_MODEL_ID`, and existing profiles. New example changes `profile`, `policy.preservation_mode` (`pixel_exact` to `semantic`) and `editor.local.service.capability_evidence_path`/`capability_evidence_sha256` plus `concurrency_evidence_path`/`concurrency_evidence_sha256` to the fresh project-local reports. The first real correction route load proved an existing identity contradiction: live `SdxlQualificationReport.model_id` and `SDXL_MODEL_ID` are `sdxl-inpaint-0.1`, but the validated route and every profile demand `sdxl-inpaint-1.0`, causing `CorrectionProductionError` after successful base/concurrency qualification. Amend this task to align the route identity with the exact approved artifact in the validator, production route and all five profiles; reject the old value instead of aliasing it. Add override/failure tests. `correction.candidate_policy.ordered_service_ids` remains explicitly `[sdxl]`; provider/device/GPU/RAM/VRAM/concurrency/image geometry/inference/deadline/lifecycle settings remain unchanged. Cloud planning fallback remains disabled and no image cloud route is enabled. The retained model ID constant is artifact-bound, not a hidden deployment choice.

## Completion report

- **Work completed:** Created a separate SDXL-only semantic profile bound to the new base and two-caller reports. Corrected the pre-existing `sdxl-inpaint-1.0` route/config validator identity to the actually qualified `sdxl-inpaint-0.1` artifact identity in all five SDXL profiles. Added a test that rejects the old alias.
- **Result and evidence:** Real SDXL base smoke: five cases passed, service stopped, post-run board VRAM 0 MiB. Real service concurrency smoke: two callers passed with observed overlap, service stopped, post-run board VRAM 0 MiB. Profile `doctor` passed without credential access or model load. `load_sdxl_editor_capabilities` and `_load_route_capabilities` accepted the new reports/model identity, and `correction_production_from_settings` created the durable app with route `sdxl-qualified-b2bb7578085b32aead40f282`. An in-memory 64-zero digest override failed closed. Focused config/production tests passed 121/121. Full aggregate/Ubuntu CI are pending after concurrent operator work freezes.
- **Important changes and reasons:** The old route said `1.0` even though `local_editor.SDXL_MODEL_ID` and the real immutable report say `0.1`; it made an otherwise qualified editor unreachable. The replacement constant is artifact-bound and the model selection remains explicit in validated YAML. The new case profile avoids changing default `pixel_exact` behavior.
- **Problems, risks and remaining work:** The base report verifies SDXL backend controls, and the service report verifies overlap; neither proves prompt correction/naturalness. The tracked example references ignored local evidence and will fail on a host without matching files. The white-handle diagnostic uses a correction target prompt different from its actual source-generation prompt; that distinction is recorded and cannot be promoted to a matched-upstream case. A separate matched blue-handle no-op case is prepared. Genuine durable submission/review and full cross-platform release gates remain.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Case profile identity | `profile` | Required profile identifier in `RuntimeSettings` | New R1 profile | `doctor` and validated load; wrong profile/request identity rejects in correction contracts | Configurable |
| Semantic rather than pixel-exact preservation | `policy.preservation_mode` and per-request `policy.preservation_mode` | `semantic|pixel_exact` enum and route capability admission | New R1 profile | Non-default semantic load plus existing SDXL pixel-exact unsupported test | Configurable |
| Fresh SDXL base evidence | `editor.local.service.capability_evidence_path/sha256` | Project-local contained path, immutable digest and current implementation/model validation | New R1 profile | Real report load; tampered hash failure | Configurable/artifact-bound |
| Fresh two-caller evidence | `editor.local.service.concurrency_evidence_path/sha256` | Project-local contained path, digest, source/base binding and observed overlap | New R1 profile | Real report load; tampered hash failure | Configurable/artifact-bound |
| SDXL route model identity | `editor.services.sdxl.model_id` | Must equal exact approved `SDXL_MODEL_ID` and current qualification report; reject prior mistaken alias | All five SDXL profiles declare `sdxl-inpaint-0.1` | Non-default old `sdxl-inpaint-1.0` rejection and real new-report correction-route load | Configurable selection constrained by artifact identity |
| Candidate route/cloud policy | `correction.candidate_policy.ordered_service_ids`, `requirement_planner.gemini_fallback.enabled`, `editor.services` | Explicit validated route list and provider selection | New R1 profile retains SDXL-only/disabled fallback | Profile inspection plus unsupported route failure | Configurable |

## Handoff

- **Current status:** Profile and real SDXL route reachable; full E2E not run.
- **What was already done:** Fresh SDXL five-case base plus overlapping two-caller service evidence, zero post-run VRAM, corrected exact model identity, profile load and composition acceptance.
- **What the next agent must do:** Run genuine Qwen-first durable cases and trusted reviewed authorization, then full Windows/Ubuntu gates after operator work freezes.
- **What must not be repeated:** Do not reuse old hashes, silently enable cloud/FLUX, or call the qualification output a full correction result.
