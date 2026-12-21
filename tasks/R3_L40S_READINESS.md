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
| Graph | FLOW-1041 passed delta review. Seven scoped renders check their own placement, inputs and producer chain. The FLUX service proof stays protected under every cut. Shared knowledge and DINO files are validated at a sibling path before replacement. A hard process kill can leave a stage file outside the published path. |
| Timing | Original 430 minutes plus six scoped render minutes, 20 reserved, 24 slack. Other unresolved durations are unmeasured. CLOCK-1041 binds the original start and charges preparation against the same window. The supervised bootstrap and plan must share the origin. | The operator supplies the original Unix UTC epoch from provisioning. The printed stage command must carry it. The gate uses supervised `run_plan.sh --phase bootstrap` and `run_plan.sh --phase plan` with the same marker.
| Transfer | The knowledge directory alone totals 904,087,415 bytes before packing. Smoke staging writes to `runs/vast-inputs` with a 268,435,456 byte file limit. Placement reads `runs/vast-transfer`. Verify the separate archive transport and placement dependency. Do not upload during preparation. |
| Qualification | Check base, service and Images Edit report producers and their same-rental consumers. Count qualification is currently a separate 60-image diagnostic. It does not confer authority. Explicit attestation requires eligible verified evidence. A missing or failed result cannot pass. |
| Actual flow composition | The PM merged each flow over the real generated L40S base and called `load_runtime_settings` in memory, before report binding. All three required flows, follow-ups and both optional editor profiles refused. Only count verification loaded. Generation has no listed language authority and second reader. Edit requests automatic references with a ledger-only judgement that cannot accept a listed authority under 706. A fixture with a stand-in authority does not qualify this deployment. |
| Language qualification | `scripts/lmf691_negation.py plan --profile configs/evaluation/lmf691-negation-l40s.example.yaml` identifies the frozen 74 rows (156 wanted, 69 excluded), maximum 222 local calls. A 27B pass requires at least 90% entity accuracy, zero admitted exclusions and matching weight and projector hashes. It would not on its own approve edit references. The earlier 712 edit result missed its bar. No reader grant crosses model, cohort or ledger boundaries. |
| Coverage | Verify hosted store authority, enabled OCR, likeness and reference routes independently. Decision 1040 does not give the local planner a Claude route. Labels passed [browser QA](R3_LABELS_1008D.md). |
| Second VLM | Decision 835 requests a separate labelled Qwen4-35B-A3B UD-IQ3_XXS arm. [Publisher metadata](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/3260a77d6f04ad2a5b227b1915b6a1d148140fad/UD-IQ3_XXS) lists two parts. Recheck revision, digests, projector, supported launcher and schedule at acquisition. No weights acquired here. |

## Remaining offline dependencies

1. **Profile sources and lifecycle.** The managed local 27B candidate can be composed from the generated host base with the existing local measurement overlay. The record of a real 691 run must be verified before adding the planner identity. C11 correction cannot accept a planner-only ledger for automatic reference retrieval. Do not import the laptop grant, change merged behavior, disable references, or reuse the decision-712 failed evidence.
2. **Evidence staging.** Host `requal-*-images-edit` uses the dev-derived config. Its WeeLLM base proof still names a previous Windows run. Use the configured same-rental base and concurrency reports for the selected listener before running Images Edit. Preserve the existing binding and artifact validators. A missing report cannot be replaced by an old digest.
3. **Transport.** Keep smoke input files and the verified data transfer separate. `vast_flow_profile transfer-list` packages whole registered subtrees. Screen for irrelevant or unapproved data before any transfer. The existing `stage --inputs-dir` path is unsuitable for the archive. Transport must preserve the pinned endpoint, use bounded memory and reconstruct the exact file and manifest under `runs/vast-transfer` for `place-transfer`. No hardware or account action during offline review.
4. **Additional model.** See [source research](../docs/note/R3-vast-round-plan.md#qwen4-artifact-research-dec-21). Verify the complete ordered set for bootstrap, offline preflight, serving, planning, scoring, and reported identity. Preserve single-file profiles and their hashes. A partial set must never present a usable checkpoint. Keep the extra arm distinct and avoid claiming L40S authority from a different model.

## Research evidence

| Question | Primary source | Read | Result | Class |
|---|---|---|---|---|
| Scope and limits | Decisions 485, 505, 508, 835, 924, 926, 1017–18 | Raw | One rental last, unchanged R-261 thresholds | Documented |
| Which dependencies gate the flows? | `configs/vast/`, `vast_{flow_profile,host,remote_session,gpu_roster}.py`, `scripts/vast/`, b4f27105 | Raw | Render, lease, transfer, schedule and credential-free offline boundaries above | Source-verified |
| Does current profile generation work? | Project Python, host CLI and config loader, local profile and input inventory, Dec 21 | Raw | Two loads and one member comparison passed. Missing source approval. | Experiment |
| How many artifacts? | Publisher revision above, public Hub metadata only | Raw | Two weights and the F16 projector. No runtime proof. | Documented |

## Configuration audit and tests

| Behavior | Validated setting | Validation | Example | Override and refusal | Class |
|---|---|---|---|---|---|
| Render selection and producer order | Host step commands, inputs and dependencies | Known earlier producers, real profile and plan consumption | l40s-host.json | Vary availability and cut prefixes. Stale output or failed placement never authorizes launch. | configurable |
| Time and cuts | Step minutes, timeouts and session cut order | Existing positive validation, distinct nonblocking IDs | Seven renders, 480/20 session | Changed duration affects estimate. Unknown, repeated, invalid duration and missing producer controls. | configurable |
| Count no-cloud check | flow-profiles.json stages, count-verify-config policy | Configured local-only obligation | Existing hosted stage | Count-only works without editor. Missing or open policy refused. | configurable |
| Shared publication | Service document output paths | Validated sibling, same-directory replacement | Knowledge and DINO | Independent target changes and denied redirects, loader rejection, interrupted write and replacement failure | configurable |
| Service integrity | Containment, staging suffix and prior-file retention | No publication of a failed candidate | Existing YAML loaders | Failed writer preserves earlier generation inputs | safety-bound |

FLOW checks on Windows via project test_slot.py. The initial mixed selection had 45 existing tests pass and exposed incorrect assumptions about the known combined-flow refusal in new tests. Final focused groups in `test_vast_l40s_flow_selection.py` and related importers reported 13, 27 and 1 passes. The shared-publication fix passed 12 focused cases. Four graph and four publication mutations caught. Ruff and scoped mypy passed. Independent QA confirmed the publication repair. No live or timing measurement.

| Behavior | Validated setting | Validation | Example | Override and refusal | Class |
|---|---|---|---|---|---|
| ARM27 profile | `lmf691-negation-l40s.example.yaml` model ID, base, role bindings and runtime destination | Both standalone roles must use the matching primary managed vision pair | Generated L40S profile | Real 27B load, swapped or missing IDs, second transport, external or merged mode refused | configurable |
| ARM27 paths and limits | Runtime and report paths, frozen set, thresholds and calls | Contained create-only output and frozen-set checks | Same 691 limits, isolated L40S output | CPU double writes at override, outside target refused, manifest tampering and attempt mismatch tests | configurable |
| ARM27 evidence | Single-pair descriptor and identities | Artifact digests bind both measured roles | Original frozen fixture | Existing digest checks and cross-model negatives | artifact-bound |

ARM27 verification used the project interpreter and limiter for `pytest -n 0 tests/unit/test_lmf691_negation.py`. Initial 121 passed, one failure because the test expected a missing ledger in a used checkout. The isolated checkout fixture passed on targeted retest. After QA, the identity, transport, standalone and output checks passed 26 focused cases with 100 deselected. Three initial and six changed-line mutants were caught. Ruff passed and the independent delta review closed ARMQA-1 and ARMQA-2. The negative inference double produced a failed report as expected. No historical ledger was read or changed.

## Handoff

- **Current status** Offline preparation in progress. PM logs task-specific configuration audits and tests with each accepted change.
- **What was already done** Registration, static host trace, local input inventory and generated profile loads.
- **What the next agent must do** Resolve independent offline defects, then review the assembled kit and project audit before notifying the user about rental readiness.
- **What must not be repeated** Duplicate model runs, changing protected thresholds, counting desktop qualifications as rental proof, or measuring work from a new clock after setup.
