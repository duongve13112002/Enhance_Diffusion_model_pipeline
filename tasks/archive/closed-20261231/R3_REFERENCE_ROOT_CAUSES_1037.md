> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Reference editing and CI timing | 1037 | Step 0

**Status** — Approved Dec 20 13:08 ICT. Implementation on main. Evaluation closed, partial outcome. A first. B runs independently where capacity permits. No change to server models or required CI policy. R-090, R-206, R-235, R-242, R-247, R-254, R-256, R-260, R-261, R-267.

**Goal** — Demonstrate that a permitted reference influences the intended edit and that unsupported edits still stop safely. Reduce the duration of the same CI checks. Stop with a before/after report including unresolved causes. No language rules, case IDs in production, prompt-specific fixes, model tuning, new rental or L40S run. The current laptop VLM and diffusion models stay in place. Keep server model selection separate.

## Evidence and uncertainty

| Observed on a75d4cb6 | Interpretation to test |
| --- | --- |
| 20 generation requests yielded 18 images, each paired with ImageGen. 19 edits were submitted. 17 returned their exact input and 2 refused size. X05 had no source. Zero edits reached FLUX. | Editor quality remains unmeasured for this flow. A generated image, HTTP success or an unchanged source is insufficient. |
| 39 planner calls had no image. 24 audit calls in 12 edits saw only the source. None of 93 Haiku receipts contained any of the 12 distinct sample hashes. There were 21 attachments over 19 submissions. | The selected path has an information gap. This does not establish that every stop was caused by missing reference context. |
| 10 open reviews, 5 invalid or incomplete plans, 2 size refusals, 1 verifier conflict and 1 final SAM failure. Some cases have multiple contributing factors. | Freeze the first terminal reason per stage plus secondary evidence. Reconstruct only what the artifacts prove. |
| R04, R07 and X07 classify existing objects as additions. X01 asks which sample despite one attachment. X02 describes dark blue with a green sample. | Test operation selection separately from sample access. A sole attachment does not by itself authorize every use. |
| Dispatch 50560553292 took 45m14s and main 50564912766 took 51m58s on the same SHA. Coverage merge took 32s per run. Windows shards spent 658–2537s in tests. 707 of 1283 files used file size. | Probe repeated analysis and load imbalance independently. Report queue, setup, execution, coverage and local prepush separately. Do not sum parallel workers as wall time. |

## Active task list and deadlines

ICT (UTC+7), go received before Dec 20 at 14:00. These are estimates. Reforecast at the first missed dependency and keep the deliverable visible. B cannot delay A. PM owns the causal tests, evidence, approvals, Git and delivery. Proposed staff are native Codex Sol 6.2 high for cross-module work and a fresh independent reviewer per task. Assignments and progress in the local PM tracker.

| Due ICT | Owner and work | Evidence required to close the step |
| --- | --- | --- |
| Dec 20 15:30 | PM · A0. Freeze baseline, contract and holdout before changes. | Map the 39 stages and one skipped dependency. Record allowed references, declared roles, visible inputs, target, action, first stop, dispatch and raw vs delivered hashes. Publish the planned comparisons and retain original verdicts. |
| Dec 20 17:00 | PM + CI worker · B1. Profile test distribution and repeated scans. | Inventory discovered tests and serial flags. Estimate per-OS load from available history and label missing data. Freeze comparable sources, worker count and measurement method. |
| Dec 20 19:00 | A1. Make initial planning respect the actual request type. | Validate source and reference eligibility before avoidable paid work. A supplied canvas uses edit intent once. Plain generation stays text-only. Preserve the existing permission ceiling and one request ledger. Show existing-target vs add vs preserve across unseen objects. |
| Dec 20 21:00 | B2. Trial OS-specific shard weighting and reuse of read-only analysis in tests. | Recompute affected scopes for each mutation. Prove original inputs immutable, all negative controls still detected, no missing or duplicate test IDs per OS. Keep only measured improvements. |
| Dec 20 23:00 | A2. Carry authorized visual evidence through planning, audit, editing and verification. | Inspect the actual outgoing payload at each relevant boundary. Prove source vs reference roles, order, original/transformed hashes and scoped permissions. Wrong, missing, ambiguous, revoked or stale evidence must refuse safely. No implicit extra cloud call or silent truncation. |
| Dec 21 02:00 | A3. Reconcile actionable edits with preservation, count and refusals. | Record precise stop reasons without private payloads. Keep source-only observation distinct from reference-aware judgement. No global edit expansion, relaxed counts or automatic pass on an unchanged, unverified or unsupported output. Preserve R03/R04 lighting as a separate diagnostic. |
| Dec 21 06:00 | PM + independent QA. Class-wide regression review and integration candidate. | Focused CPU, property, negative and changed-line mutation checks, configuration audit, scoped imports, lint and typing. A and B separately reviewable and reversible. No test or worker launch during GPU runs. |
| Dec 21 10:00 | PM · CI. Compare timings on the scheduled Windows + Ubuntu batch and automatic main checks after a green promotion. | Full test membership and serial lifecycle preserved, Ubuntu coverage at least 85%, no disabled checks, no approvals bypassed. Restore private visibility. A failure triggers diagnosis and a revised ETA. |
| Dec 21 16:00 | PM · A4. Laptop validation and HTML. | One approved pass, original/effective prompt, prepared vs sent vs received, raw vs delivered image and precise failure stage per request. Report all classes. No other queue item starts under this plan. |

**Dec 20 checkpoint (ICT)** — A0 frozen at 13:11. B1/B2 built at 14:03, reviewed at 14:44. A2 built at 14:37 and A1 at 14:51. A3 and QA corrections passed delta review at 15:37, inventory checks at 15:40 and all mutation controls by 15:55. Integrated at 15:55. The evidence map separates observed actions from replay, with unknown historic choices labelled. The matched seven-test timing improved from 676.69 s to 139.34 s. No full CI or successful live edit can be inferred from these checks.

**Delivery, Dec 20 ICT.** Initial dispatch 50606046251 exposed 35 distinct failing tests. Corrected and independently reviewed. [Manual rerun](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/50612401741) passed 18/18 by 18:05. Main ee10dc31 [automatic CI](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/50616698504) green and private visibility confirmed by 18:46. Active FLUX routes requalified by 19:06. GPU released at 20:51. [30-case outcomes and open causes](../docs/note/R3-flux-ref-laptop.md#laptop-outcomes-at-ee10dc31-dec-20-2026) at 20:54. A is partial. No direct edit reached FLUX.

**B results.** Manual wall 2714 → 2650 s (−2.36%). Slowest Windows test step 2537 → 1729 s (−31.85%), Ubuntu 2456 → 2510 s (+2.20%). Only Windows reached the proposed 20%. Main wall 3118 → 2570 s includes a 553 s baseline queue, with longest Ubuntu test step 2533 → 2431 s. These single-run comparisons include other changes. Keep per-file measurements, coverage and serial checks. No new suite for timing.

## How to prove a cause

1. **Separate two effects.** On the same synthetic, authorized inputs compare the historical path, edit-aware planning alone, reference visibility alone where supported, and both. Use controlled responses to isolate orchestration. Label a missing or unsupported combination explicitly. Replay logs cannot reconstruct unrecorded VLM responses. Never equate a double with a live model.
2. **Test generalization.** Before implementation freeze at least six unseen synthetic pairs covering existing attributes, material, additions, location, multiple targets and two ordered samples. Use varied phrasing across the five languages. Keep the prompt and source fixed, change only the authorized sample, and require the intended evidence binding to change. Reverse roles, remove consent, permute images without updating hashes and use conflicting references. Verify that evidence is rejected or clarification requested when appropriate. Never infer correctness from a hash change alone. Keep controls separate from the historic 30.
3. **Separate transport from meaning.** For each positive fixture check the actual model-facing attachment list and decision, editor request and verifier input. The intended target must have a valid operation. Unsupported capabilities remain explicit. Confirm an unauthorized image never reaches a provider. Check preservation against the source and requested change against the sample. Validate raw and final outputs separately. Test local and hosted capability contracts with synthetic inputs.
4. **Report the result honestly.** For the live claim require real dispatch, a new raw candidate and actual verification evidence in both direct and generated-source editing. Show where the output followed the sample and where it did not. Keep a separate grade for image quality, preservation, count qualification and ambiguity. Report all 30 dispositions, generation failures and edit denominators, including absolute counts and primary causes versus baseline. Failure to demonstrate a class leaves it open. No new product pass threshold. R-261 remains unchanged.
5. **Bound the work.** One class-wide correction per supported mechanism, then the approved evaluation. Do not retry an individual image to improve statistics. Outliers with no reproducible class stay in the report. If proof fails, report what the evidence ruled out and the next discriminating experiment. Follow the existing review-round limits.

## CI limits and measurement

- B uses existing job evidence first. Collect per-file execution times where the historical slow-test lists are incomplete. Retain deterministic fallback, platform distinctions and the full test set. Validate isolation with varied mutation order. Never cache a security verdict or share mutated trees.
- Proposed performance goal is a 20% reduction in the longest test step per OS against comparable runs. The manual baselines are Windows 2537s and Ubuntu 2456s. Compare matched medians where available. Label a single run preliminary and report queue variance. No extra full suite just to measure speed. Previous local docs-only prepush was about 25 minutes and is outside these measurements.
- Keep automatic Ubuntu on main and mandatory cross-platform checks. Reusing an earlier run in place of a required check is outside this scope. A B change with no credible measured benefit stays isolated. The PM can deliver A independently.

## Configuration impact and research before code

- Current impact is documentation only. Proposed product work must inventory image rights per role, planner mode, protocol, reference limits, preprocessing, provider capabilities, VLM and editor selection, quotas, lifecycle, logs and paths. Use existing validated settings where possible. Any new deployment choice must be explicit in examples, validated on load and covered by non-default and refusal tests. Keep local Qwen, FLUX and server defaults unchanged. Keep direct user samples distinct from retrieved assets.
- Confirm the selected SDK and local adapter support each planned input before transmission, including image order, dimensions, scaling, token budget, role restrictions and failure semantics. Trace ordinary and merged planning, combined jobs, resumption and service identity. If a route cannot support the operation, refuse with a specific reason. Do not switch protocols globally or enable paid fallback.
- Before runtime edits each builder must copy the project task template, complete impact and research evidence, and record checks and final audit in its own handoff. No worker or runtime setup begins until user go.

| Research evidence | Current finding |
| --- | --- |
| generation_pipeline.py 4301–4367, 4497, 6790 and generation_planning.py 108–115 | Plan stored before source preparation. Generation invocation omits source and sets edit intent false. User references have a separate correction handoff. |
| audit_service.py 250–285, 581–593, 711, 747 and requirement_reconciliation.py 540–547 | Explicit reference scopes already exist. The selected observation protocol sends source alone. Open questions can collapse to one code. |
| observation_audit.py 587 onward and generation_request_images.py 247 onward | Target eligibility and configured source bounds are distinct constraints. Preserve exact-source refusal unless an explicit, authorized resize is selected. |
| Local runs/fluxref1019/1035 study.json, admission-final.json, geometry.json and original stage records | Measured observations and offline action replay, with no edit quality proof. |
| .github/workflows/cpu-ci.yml, scripts/ci_test_shard.py, tests/unit/test_auto_reference_reader_inventory.py and local labels1008d/CI-TIMING.md | Shared weights, size fallback, repeated parsing and separate mandatory triggers. |

## Approval and cost boundary

**Approved in 1038** — A and bounded B through offline verification and normal CI. One repeat of the approved 30 synthetic cases on laptop, including a first pilot counted once, using the same temporary Haiku 5.5 evaluation arm and local FLUX. Hard cap 200 combined logical calls from the remaining allowance and USD 8 maximum for the new window, whichever binds first. Test images only for planning and verification under the reviewed grant. No private images, purchase, rental, fallback or retries. Use ImageGen for each actual FLUX output at the same effective boundary, disclose any differences. An early safety stop counts and is reported. The previous 1035 window stays closed.
