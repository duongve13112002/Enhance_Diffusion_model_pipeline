# FLUX.2 Klein masked edits with two references

**Needs a new recording (decision 1064).** The live results below predate the FLUX reserved-token refusal and the editor-text keys, so they do not qualify the changed source ([editor text](../editors.md#editor-text-1064)). Nothing was rerun.

## What the offline changes address (1040)

The [laptop outcomes](#laptop-outcomes-at-ee10dc31-dec-20-2026) remain the last live measurement. G02, G03, X01 generation and X09 generation stopped before FLUX. The planner response failed schema validation. Its selected provider, model and response digest matched the historical evidence, but those records cannot retroactively issue the new call-specific proof. No extra successes are counted.

R05 and R07 motivated separating preserved participants from absent objects. X02, X07 and X10 motivated separating the user's target text from the segmentation query. X04 demonstrated an actual transfer but also included a contradictory keep instruction for the requested change. CPU fixtures exercise new objects, two planner revisions, changed participants, contradictory proposals, a different valid box and swapped roles. [Evidence and limits](../../tasks/archive/closed-20261231/R3_DISPATCH_PLAN.md) cover only the tested paths. The effect on real segmentation, planner interpretation, image quality and latency is unknown. Requalify changed model-facing scopes before any separately authorized live evaluation.

## Comparing edits across the same requests (1038)

The original laptop study at `a75d4cb6` produced 18 generation images with 18 matched controls. None of 19 submitted edits reached the editor. Seventeen returned the source, two exceeded its size limit and one further edit had no generated source. Across 93 successful calls the planner received no images and the auditor received only the source. No receipt included a sample digest. This evidence isolates a missing input and leaves the effect on editor quality unknown.

[The new path](../generation-pipeline.md#editing-a-supplied-canvas-with-samples-1038) separates operation selection, reference visibility and edit authority. The 2×2 CPU control exercises independent input factors. Six paired synthetic requests in five languages change sample bytes while holding the prompt and source fixed. Separate controls change labels with fixed bytes, veto cloud comparison, corrupt evidence and simulate editor timeouts. These tests exercise real composition with provider doubles. They do not measure model quality.

For the [approved repeat](../../tasks/archive/closed-20261231/R3_REFERENCE_ROOT_CAUSES_1037.md), the ordinary generation endpoint uses the registered generation verifier stage even on an input edit. Its planner receives edit intent. Merged planning is off and does not inherit edit authorization. The older 1035 window remains closed.

### Laptop outcomes at ee10dc31 (Dec 20, 2026)

R-090, R-206, R-235, R-242, R-247, R-254, R-256, R-260, R-261. One submission per eligible stage. Local evidence in `runs/fluxref1019/1038/` includes `index.html`, portable `E2E-30.html`, and each stage's job, receipts, verified hashes, images and judgement. No retries. The pilot counts once. The 13 separate qualification outputs test the two active routes only. Eight unrelated composition checks remained unqualified or stale. No fallback.

| Flow | Submitted | New FLUX images | Result |
| --- | ---: | ---: | --- |
| Generate only | 10 | 8 | 3 unmet, 5 unverified, 2 failed. Median 201.69 s among the eight with images. |
| Edit a supplied image | 10 | 0 | 8 exact sources returned, 2 rejected for size before paid calls. Direct edit dispatch remains unproven. |
| Generate then edit | 10 + 8 | 8 + 1 | 2 missing sources. Seven edits returned their source. X04 passed the edit only. Median source generation 67.94 s among eight outputs. X04 edit 113.21 s. |

No complete automatic passes across 30 cases. All required stages must pass. These are job durations excluding service startup and the separate control. Generations fell from 18 to 16 of 20. The four early stops were invalid planner responses (two invalid fields, one target kind, one negative binding). All 16 executed prompts matched the submitted text. None of the four stops tests FLUX. Seven generations carried a count qualification cap. G05 shows two coffees and one cake despite an uncertain verdict.

- **Exposure.** All 16 admitted edit planners saw the source alone. Ordered samples reached 24 audits and 13 verification calls across 12 edits, previously zero. The other four admitted edits stopped on planning or binding. 90 successful Haiku calls, zero API errors. Ledger estimate USD 0.1428178 under the USD 8 limit, separate from billing. Even counting the full 20 local concept slots bounds combined use at 110/200.
- **Dispatch.** One of 18, previously zero of 19. X04 bound source `c47094b1`, silk `2b8565c8`, instruction `8a095034` and raw/delivered `30da22a5` (SHA-256 prefixes). The final verifier received source, candidate and reference in order. White became glossy purple. Both front buttons remained. The source already missed the requested three. Some light and background drift is visible. The instruction listed the scarf for both change and preservation. This proves transport and an actual edit. Color was explicit in the text, so the sample's independent effect is unknown.
- **First stops.** Two size refusals, four planning or binding failures, five scope or attribute refusals, three addition or placement failures and three SAM misses. R05 and R07 show named preservation becoming negative targets. In R07 visible wheels were judged a violation. The generic scope code cannot establish this was the sole blocker. X02, X07 and X10 had non-English region descriptions and zero candidates, versus one for the English scarf. Different scenes prevent a causal language claim.
- **Controls.** 17/17 outputs paired with ImageGen using the same effective instruction, and the same ordered inputs on X04. Sampling, geometry and native mask support differ. G01 showed four eggs versus five, G07 included prohibited motorbikes versus an empty street and G09 missed the clothing and hat details. These differences concern rendering. They cannot explain upstream stops.

**Next discriminating test, proposed.** Freeze paired requests that differ only in preservation versus absence. Trace planner output through the action decision while holding observations fixed. Separately compare the same segmentation inputs with localized and canonical object descriptions. Test whether a safe original prompt can proceed when optional planning fails, preserving edit scope, mandatory samples and unverified status. No authorization to expand scope or repeat the live run.

## Original qualification scope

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

## Model and pipeline diagnosis (1030)

R-090, R-206, R-254, R-261. On `a75d4cb6`, compare two configured planner backends and two v15 instruction modes, each once on eight fixed English prompts. The request included six local changes and two whole-scene controls. No images went to Haiku. No retries, escalation, editor or downstream model calls. The comparison used 16 local Qwen3.5-2B GGUF and 16 Haiku 5.5 calls out of 1,000 combined. A separate setup refusal before reservation had no provider call. All 16 cloud receipts verified identity and zero images.

| Planner and mode | Trusted local plans | At least one permitted attribute on the intended object | Global controls without an edit |
|---|---:|---:|---:|
| Qwen, generation | 5/6 | 0/6 | 2/2 |
| Haiku, generation | 5/6 | 5/6 | 2/2 |
| Qwen, edit | 5/6 | 0/6 | 2/2 |
| Haiku, edit | 4/6 | 4/6 | 2/2 |

The input-image path calls `plan_generation_prompt` without images, with `edit_instruction=False`. The edit-mode contrast changes the prompt and admission contract. It is not a second end-to-end job. For each trusted ledger we treated each requirement separately as violated in `observation_audit.edit_schema`, with the original policy and deployment ceiling. The Qwen roof response digest reproduced 1029. The whole first sentence became global lighting with no local action. In the generation arm Haiku attached both red tile and twilight to the roof. Only the tile was actionable. The scarf and moonlight case showed the same limitation.

`change_kinds.SCOPES_BY_KIND` allows lighting or time only on the whole image. `_single_attribute_target` requires both an attribute row and an attribute change. With a synthetic copy of each bound Haiku lighting row, changing just the change kind to attribute restored target selection in that helper. This does not authorize a relabel or global permission. Following 1032, report the primary object change, preservation and lighting nuance separately. A missing standalone lighting action does not establish an image failure. Inspect a real candidate before attributing appearance to the diffusion model. No change to explicit requirements or edit permissions.

The numbers measure partial action availability. Seven of nine actionable Haiku plans lacked a separate preservation row. The sail plan had explicit sea and sky exclusions. The lamp preservation row referred to the lampshade. Backend bundles differ, so this does not isolate model weights, establish a server result, prove image success or identify the unrecorded audit question. Local evidence and the offline report are under `runs/fluxref1019/1030` in `matrix.json` and `FLUX2-E2E-1030.html`.

## Conditional E2E comparison (1033, R-235, R-261, R-267)

The user wants a matched ImageGen comparison once the pipeline runs reliably. Decision 1034 expands the laptop comparison to 30 multilingual cases, separate from the L40S benchmark. Confirm the supported profile, qualification, service health and executable local planning on the selected configuration before spending image inference. Keep failed planning outcomes visible. Passing CI alone cannot establish readiness.

1. Start with the cabin and the two ordered references. Record request, chosen target, mask, both actual editor and verifier input rosters, raw FLUX output, delivered image, verdict, timing and peak memory. If planning stops, report the stage and preserve the unchanged result. Do not present a direct editor probe as an end-to-end result.
2. Ten generation cases, ten edits of fixed images with references, ten generation-then-reference-edit cases. The PM selected Vietnamese, English, Japanese, Chinese and Spanish, two cases per language per flow. In the combined flow use the actual generated image as the edit source for both tools. Retain intermediate and final verdicts. A failed generation leaves the edit unrun and the case in the denominator. Score the main change and preservation separately. For the roof and scarf, describe lighting qualitatively. A lighting nuance alone does not fail these diagnostics. Keep the original instructions, application verdict and any disagreement visible. No global permission or scoring change elsewhere.
3. Compare each actual FLUX image against ImageGen using the same effective instruction, source, masks where supported and ordered references (1036). Preserve the same upstream steps and intermediate inputs. Reuse the existing roof control if inputs match. Disclose mask and resolution differences. Show inputs, raw and delivered images, comparison and failure attribution in offline HTML. No per-image tuning. Decision 1035 authorizes the remaining 968 calls for the approved list with temporary Haiku 5.5 primary planning and verification of test images only. No private images, new credit or rental. This is a separate local evaluation profile. Server and product defaults remain unchanged.

The local preview and case inventory are `runs/fluxref1019/1034/E2E-30.html` and `cases.json`. Generation prompts derive from the 779 set. Translations and new reference requests are separate diagnostic cases. The nine fixed sources and two initial references are pinned there. Eleven additional synthetic assets are bound in `runs/fluxref1019/1035/fixtures/manifest.json`. The local dashboard is `runs/fluxref1019/1035/index.html`. Report each real stage, including failed submissions. Verify prompt, candidate and delivery digests, and reconcile the provider ledger with receipts. The locally reviewed test fixtures and results stay out of Git.
