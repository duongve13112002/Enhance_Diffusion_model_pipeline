# FLUX.2 Klein masked edits with two references

Decision 1019, R-003, R-029, R-235, R-261 and R-267. Use the [laptop overlay](../../configs/overlays/flux-ref-laptop.yaml) for local evaluation with the native mask endpoint. [N018](N018-editor-reference-limits-and-evidence.md) explains the distinction between model limits and measured support.

## Setup

1. Use `image_correction.vast_flow_profile.merge_overlay` to merge the fragment into a local copy of `configs/dev.yaml` or `configs/evaluation/r3-gen-8gb-correction.example.yaml`. Revalidate with `load_runtime_settings`. The fragment leaves the model, endpoint, grants, global route and retrieval policies unchanged. Keep global references disabled. The two inputs are additional to the source. Both use one size, with at most 1,048,576 pixels each and 2,097,152 total. Strict overflow refuses a third. The native route uses `flux_reference_compact_v2`. The 512-token prompt limit is independent of the image count.
2. Keep service and route limits aligned. The 64 MiB body and two-item batch require at least 179,485,360 bytes for the encoded worker frame. The example provides 256 MiB. Bind a verified base, concurrency report, private HTTP report exercising exactly two references, then the served Images Edit capability. Use `flux2-service-qualification`, `flux2-http-qualification` and `python -m image_correction.images_edit_qualification` with the [editor operator guide](../editors.md) and the same local hardware and listener settings. Validate each route with `scripts/check_evidence_composition.py`. Changing the shared frame can invalidate generation and global evidence too. No local evidence files or image bytes ship with the overlay.
3. For an input-image correction, submit one source and two ordered caller illustrations through `generation-jobs/2`. Use the normal `python -m image_correction` entry point for the correction listener to install the generation extension. The generation registry must be enabled, correction set to `after_generation` and the selected native route qualified. Match the correction limit to two and use the documented interruption policy `fail`. Keep caller permission and the profile local-only. Uploaded illustrations confer no automatic retrieval or identity rights.

## Laptop observations on 2026-12-20

RTX 5070 Laptop, 8151 MiB, Windows, driver 621.40. Input and outputs are local under `runs/fluxref1019/20261220a`. No cloud calls. The visual observations are PM inspection, separate from user labels.

| Probe | Observation | Limitation |
|---|---|---|
| Native smoke, full white mask, seed 240913 | A showed a red-orange roof in daylight (103.42 s). B showed twilight with the pale roof (110.00 s). A+B showed both changes (110.42 s). Peak board memory 4418 MiB. | A+B added lower-right boulders over open water. All three exceeded 60 s. No outside region to measure. |
| HTTP, synthetic mug references | Two references accepted. A 1040 × 1040 input was refused before admission. | The blue mug gained two partial handle ends on the left. |
| Images Edit, 512 × 512 source, center 256 × 256 mask | Two references observed. Three rejected. The reference case took 106.5 s. The roof became red and a chimney appeared. The sky stayed bright. | Outside the mask, 196,545 of 196,608 pixels differed from source, mean absolute channel difference 8.38/255. No pixel-exact guarantee. Three paired control rounds batched. The reference call was separate. |
| One local pipeline job | Two original 512 × 512 uploads validated and persisted in order. Source verifier found one unmet requirement. Correction failed in the queue before editor dispatch. Original returned with `not_met`. | No post-edit verification or end-to-end quality pass. No visible text or watermark on the inspected probe outputs. An automated zero-leak result remains unmeasured. |

## Requalification after the repair

The local baseline and two-reference profile retained valid base and service proofs. Both rejected the stale HTTP report. The corrected implementation passed the baseline global, HTTP and masked edit qualifications and the two-reference HTTP and masked edit qualifications. The first baseline HTTP attempt missed a two-request batch. A fresh attempt using the same 100 ms window passed. All five baseline profiles and the scoped two-reference listener and route loaded with the fresh evidence. The refresh used local inference only.

The final local reference reports are under `runs/fluxref1019/20261220b`. HTTP exercised two references and refused an oversized input. The Images Edit reference case took 138.20 s. All ten Images Edit output files matched the initial trial byte for byte. This measures transport and repeatability on the fixture. It does not resolve the preservation or latency misses.

## Handoff and display

The stored request included the reference-plan digest. Creating a gate invocation before passing its trusted prior caused the digest check to reject the valid plan. A replay of the stored inputs reproduced the failure at the gate constructor. Pass the prior at construction and keep digest, source and identity checks in place.

The test UI reads the edit plan independently from the child correction's dispatch summary. Planned images are not proof of dispatch. A failed job without receipts must leave dispatch unavailable. This does not add a reference upload control to the UI.

## Authorized end-to-end recheck (1029)

The user allowed one additional local submission after the fix. With the same source, ordered uploads and original prompt, the child reached planning. The original construction failure did not recur. The source verifier marked the roof unmet and the rest of the scene preserved. The local planner classified the roof request as global lighting or time. Global edits were disallowed. The recorded stop was `audit_plan_open_questions` (G01, `planning_requires_review`). The precise open question was not stored. Do not infer that the classification alone caused the stop.

The job took 112.39 s from creation to terminal state. Planning took 75.36 s, source verification 17.48 s and correction admission and planning 19.28 s. Two uploads were planned and persisted. There was no confirmed editor dispatch, candidate or post-edit quality verdict. The output was the unchanged source labelled `not_met`. The diagnostic ImageGen comparison used the same caller instruction and three inputs outside the project pipeline. It changed the roof and also relit the whole scene. It was not a mask-matched test or a substitute for a pipeline result.

Local evidence is under `runs/fluxref1019/20261220c`. No more submissions, per-image tuning or L40S benchmark in this trial. The laptop results do not certify R-261.
