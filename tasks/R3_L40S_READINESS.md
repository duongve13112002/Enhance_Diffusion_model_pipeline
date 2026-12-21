# R3 L40S readiness | 1041

**Not ready to rent.** Zero rental jobs, zero new image or provider calls. The PM owns integration. R-090, R-218, R-235, R-249, R-250, R-258, R-261, R-267. [Order](IMPLEMENTATION_PLAN.md) and [current status](STATUS.md).

## Step 0

- Keep the primary 27B VLM and FLUX.2 GGUF roster, existing evidence and edit permissions. No deployment budget changes or automatic authority. One L40S, 480 minutes all-in including provisioning, staging, downloads, work and teardown (505/508). No live step until all offline requirements are resolved and the user rents and gives the go (1017/1018).
- Distinguish missing setup, invalid orchestration and missing empirical evidence. A successful profile load says nothing about on-card capacity or intent met. Use synthetic CPU tests for failure paths. Do not reopen the laptop study or infer consent from an edit template.
- Finish when each registered flow has its own validated inputs, runnable prerequisite path, time and resource accounting, deliverable and evidence checks. State residuals and prerequisites explicitly before the audit. Evidence from the rented machine stays separate.

## Baseline at b4f27105

| Item | Evidence and disposition |
|---|---|
| Registration | 30 cases in each of `configs/evaluation/r3-vast-{generation,edit,generate-edit}-plan.json` and 30 follow-ups for that combined cohort. No approved 30-source manifest locally. The edit template cannot stand in for source approval (485). Verify user approval, paths, bytes and bound plans before the editor starts. |
| Profiles | Offline CLI `image_correction.vast_host vram-plan` and `profile`, supplied profile figure 46068 MiB, returned success. Both generated runtime and embedding profiles passed `load_runtime_settings`. The local Qwen3.8-27B role-sharing warning is expected. `vast_flow_profile --project-root . vlm-member --member l40s --check` matched the example. |
| Memory | VLM estimate 15,726,052,960 B, declared cap 45,000,000,000 B. Including idle reserves the DINO roster reaches 49,294,967,296 B against 48,305,799,168 B. Ordinary admission must refuse (924). Only the approved isolated measurement under lease (926) can inform a new budget. |
| Graph | One unfiltered render couples unrelated flows and dropped sets. The cut list includes a required FLUX service proof. FLOW-1041 isolates each consumer and keeps required producer checks. |
| Timing | 430 minutes estimated on the original plan, 20 reserved, 30 slack. CLOCK-1041 binds the original start and charges preparation against the same window. The supervised bootstrap and plan must share the origin. |
| Transfer | The knowledge directory alone totals 904,087,415 bytes before packing. Smoke staging writes to `runs/vast-inputs` with a 268,435,456 byte file limit. Placement reads `runs/vast-transfer`. Verify the separate archive transport and placement dependency. Do not upload during preparation. |
| Qualification | Check base, service and Images Edit report producers and their same-rental consumers. Count qualification is currently a separate 60-image diagnostic. It does not confer authority. Explicit attestation requires eligible verified evidence. A missing or failed result cannot pass. |
| Coverage | Verify hosted store authority, enabled OCR, likeness and reference routes independently. Decision 1040 does not give the local planner a Claude route. Labels passed [browser QA](R3_LABELS_1008D.md). |
| Second VLM | Decision 835 requests a separate labelled Qwen4-35B-A3B UD-IQ3_XXS arm. [Publisher metadata](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/3260a77d6f04ad2a5b227b1915b6a1d148140fad/UD-IQ3_XXS) lists two parts. Recheck revision, digests, projector, supported launcher and schedule at acquisition. No weights acquired here. |

## Research evidence

| Question | Primary source | Read | Result | Class |
|---|---|---|---|---|
| Scope and limits | Decisions 485, 505, 508, 835, 924, 926, 1017–18 | Raw | One rental last, unchanged R-261 thresholds | Documented |
| Which dependencies gate the flows? | `configs/vast/`, `vast_{flow_profile,host,remote_session,gpu_roster}.py`, `scripts/vast/`, b4f27105 | Raw | Render, lease, transfer, schedule and credential-free offline boundaries above | Source-verified |
| Does current profile generation work? | Project Python, host CLI and config loader, local profile and input inventory, Dec 21 | Raw | Two loads and one member comparison passed. Missing source approval. | Experiment |
| How many artifacts? | Publisher revision above, public Hub metadata only | Raw | Two weights and the F16 projector. No runtime proof. | Documented |

## Handoff

- **Current status** Offline preparation in progress. PM logs task-specific configuration audits and tests with each accepted change.
- **What was already done** Registration, static host trace, local input inventory and generated profile loads.
- **What the next agent must do** Resolve independent offline defects, then review the assembled kit and project audit before notifying the user about rental readiness.
- **What must not be repeated** Duplicate model runs, changing protected thresholds, counting desktop qualifications as rental proof, or measuring work from a new clock after setup.
