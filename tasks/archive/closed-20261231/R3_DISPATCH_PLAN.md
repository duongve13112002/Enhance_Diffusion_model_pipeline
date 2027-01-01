> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Eligible diffusion dispatch | Decision 1040 | Dec 20, 2026

R-090, R-187, R-188, R-189, R-190, R-206, R-242, R-247, R-260, R-261. Decisions 336, 375–376, 497, 1011, 1031, 1038–1039. PM owns planning and acceptance.

- **Goal.** Preserve a usable original request when a planning response is unusable. Recover valid edits without expanding the authorized region. Keep the pipeline independently usable.
- **Done check.** Count actual model-bound calls, raw outputs, unchanged returns, and verified passes separately. Require positive CPU dispatch examples for text, supplied-image and generated-source requests and zero unauthorized sends on negative controls. No guarantee of a live improvement from CPU tests.
- **Scope.** Current generation and correction pipeline, related contracts, profiles, tests and documentation. No external enhancer connection, model switch, global substitution, new retries, CI optimization, or case-specific branches.
- **Run limit.** Freeze the previous 30 cases. Offline evidence and focused CPU checks only. One implementation per class, one independent review and one delta review. No GPU, paid or live provider calls, or repeated benchmark.
- **Trivial.** No. User read and approved Step 0 under decision 1040, Dec 20 at 21:37 ICT.

## Step 0

**Unknowns and failure modes.** A rejected model response and a corrupt identity can both surface as `planner_identity_missing`. Never authorize from that string. A preservation instruction may become absence, an existing object may be treated as missing, or a valid target description may yield no mask. Sample transport alone cannot establish correct targeting. Language and scene differ between the four SAM examples.

**Approved behavior.** For plain text only, should an authenticated, schema-rejected planner response allow the original prompt to run once on the configured generator with a permanently unverified outcome? Yes, only when independently admissible. Otherwise retain the present failed outcome. This is narrower than treating every planning error as optional.

**Plan.** Estimates from plan review, ICT. Keep the supplied-image work first in priority.

| Target | Work | Evidence to close |
| --- | --- | --- |
| Before build | Freeze the 38 stage records, two skipped edits and the 90 receipts. Classify the first stop and identify what the records cannot prove. | Digest and order checks, per-stage inventory. No simulations counted as dispatch. |
| +2 h | Separate named preservation from absence and the existing object from the desired attribute. Check additions independently of edits to present objects. | Paired preserve/remove, existing/add, target/distractor and reference-order controls on unseen objects. Reject incompatible operations and unbound targets. |
| +4 h | Trace approved scope into region selection. Compare a simple object description plus a separately bound selector against the original query. Keep required masks, protected areas, references, consent, budgets and route capabilities intact. | Inspect actual adapter inputs on CPU doubles. No mask, ambiguous selection, stale evidence, unsupported scope or missing sample must yield no unauthorized send. Real segmentation quality remains unknown. |
| +5 h | Classify malformed planner payloads before losing the failure evidence. Reuse the plain-generation path only for the reviewed subset. Leave optional enhancement modes and VLM verification on valid plans intact. | Original text reaches the configured adapter once with exact cause. No pass or correction on invented evidence. Missing or conflicting identity, image inputs, mandatory reference or text checks, policy refusal, budget, deadline, cancellation and malformed requests cannot opt in. |
| +8 h | Independent QA, focused negative tests and changed-line mutations, integration and handoff. | Report observed calls on doubles separately from live evidence. CI after review per project policy. Reforecast on a missed dependency. |

## Research required before code

Can each call be authenticated independently of ledger authorship? Which input or policy requires a trusted plan? Where do reference order, target selection and mask ownership survive? Verify the configured backend and evidence interfaces before any runtime change.

### Research evidence

| Question | Source at ee10dc31 | Read | Finding | Class |
| --- | --- | --- | --- | --- |
| Where does generation stop? | generation_pipeline_runtime.py 475–501, 840–846 and mixed_span_repair.py 556 onward | Raw | No ledger author is distinct from no response. Identity ambiguity must keep failing. | Source-verified |
| Can the original text run? | generation_pipeline.py 4286–4306, 5313–5338 and tests/unit/test_generation_pipeline_failures.py 198–208 | Raw | Existing planner-unavailable handling rejects images and labels a new image unverified. Identity failure currently terminates. | Source-verified |
| Does a switch enable unplanned edits? | best_effort_edit.py 202–240, candidate_coordinator.py 3038–3068, docs/generation-pipeline.md 207–225 | Raw | The choice is source or refusal. Required samples cannot be dropped. | Source-verified |
| Why are some attribute stops uncertain? | observation_audit.py 2395–2418, 2507–2530 | Raw | One code covers several mismatches. A miss cannot establish absence. | Source-verified |
| What did the laptop demonstrate? | [1038 results](../docs/note/R3-flux-ref-laptop.md#laptop-outcomes-at-ee10dc31-dec-20-2026) | Report and stage records | 16/20 generation calls produced images, 1/18 edits reached FLUX. | Experiment |

### Configuration impact

Planning and evidence inspection change no runtime settings. Before implementing, copy the task template and inventory decision policy, role identity, source and sample requirements, mask capabilities, verifier authority, deadlines, call budgets and output labels. Preserve existing model, device, precision, storage and service lifecycle. Any new user-selectable behavior needs explicit validated profiles, override and refusal coverage. No configuration or runtime change in Step 0.

## Offline result and limitations

No new live images, passes or provider calls. The [1038 baseline](../docs/note/R3-flux-ref-laptop.md#laptop-outcomes-at-ee10dc31-dec-20-2026) remains 16 generation outputs, one edit output and zero full passes. The frozen manifest covers 263 files, 38 submitted stages, two skipped edits and 90 receipts. Four plain stops matched planner identity and reply digest despite schema rejection. Across four edits, six apparent preservation requests had become violated negatives. A missing mask is not evidence of an absent target.

| Boundary | Evidence from CPU doubles | Limit |
|---|---|---|
| Planner to generator | Real SDKs with inert HTTP transports. Two unverified synthetic deliveries, five negatives without a generator request and one HTTP 429 after one send in independent QA. Final tracked controls cover successful delivery, overload, preflight zero, interrupted unknown and opt-in text. | Only the standalone Claude path produces the required response proof today. No replay of old records, synthetic pass or automatic correction. An SDK attempt does not prove execution. |
| Attribute change, preservation and reference order | English and Vietnamese, v15 and v16. Four valid paths reached the editor double once with two ordered samples. Sixteen controls covering missing, hidden or ambiguous participants and property conflicts did not reach the editor. v16 includes a prior attested violation. | The first reader can still misinterpret compatibility or identify the wrong object. A later affirmative proposal cannot override an uncertain or conflicting observation. |
| Region and selector | Vietnamese, Chinese and Spanish targets retained their original descriptions. The SAM request carried a separate source concept, a single positive box and the existing selector. Changed concepts, valid wrong boxes, full canvas, selection drift and replan substitutions are refused. | No prediction of segmentation accuracy. Additions still need an admissible host or placement. No expansion of user scope. |

**Review and verification.** Text review passed round two after the 429 evidence and likeness state fixes. Edit review reproduced conflicting instructions and an unrelated ROI. Round two verified both fixes but found that an upstream violation dropped compatible-change evidence. The PM retained only that evidence on status replacement, discarding a violated entity's localization. The integration regression passed 22 tests and killed the exact lost-proof mutant. No third review. The two review reports cover the preceding freezes. Focused CPU sets overlap and their totals must not be added.

Windows checks used the project interpreter under `tools/agent-workflow/test_slot.py` with `-B -m pytest -n 0` for the combined edit run. The four files `test_edit_bound_preservation.py`, `test_user_reference_audit.py`, `test_reference_region_grounding.py` and `test_observation_audit.py` passed 129 tests before the final prior-status fix. Generation dispatch passed 54 initial checks and 11 focused checks after review. Six region, four integration, one prior, four preservation, four identity and eight text mutations were detected. Initial fixture, prompt pin, reconciliation and mutation-selector failures were corrected. Two Windows fixture cleanup warnings occurred. Optional type checking across imported test helpers exposed existing out-of-scope diagnostics. The new region test passed isolated checking and scoped source mypy passed.

The combined Windows integration check ran 17 CPU files. It yielded 1,061 passes and 19 failures. One parser inventory still named the earlier Claude callback. Eighteen assertions used pre-1040 profile identities. Each of the six complete YAML files reproduces its parent bytes when just the new required true leaf is removed. The test-only history projection checks that value before removing it. No expected digest or prior run was replaced. The corrected inventory, golden and dependent profile tests passed 140 checks without warnings.

### CI repairs

[First matrix](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/50651237315) identified stale test inputs, prompt fingerprints, comparison inventories and an exact-text switch in the GPU runbook. Commit `6a712d5f` corrected them. Focused CPU results were 225 passes, one local tokenizer skip, one deselection and one dependency warning. No model artifact changed.

[Second matrix](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/50657508119) cleared those failures. One Windows test caught an independent Qwen shutdown issue. Converting a configured duration to an absolute deadline and back yielded 4.000000000000227 seconds for a four-second allowance. Each native process, custody and lease-release step now uses the smaller of the configured total and the remaining nonnegative deadline. An expired deadline still retains an unreaped process. The earlier caller limit and immediate teardown policy remain unchanged. Windows CPU checks passed 60 custody and service tests plus two warm-pool configuration tests. Three focused mutants reproduced rounding, overspending and stale release time. The comparison inventory follows the two remaining deadline expressions. See [release runs](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/workflows/cpu-ci.yml).

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| One original-text attempt | `generation_pipeline.dispatch_original_on_planner_schema_rejection` | Required strict boolean. No implicit provider or retry | Six complete profiles including dev and Linux | `test_generation_planner_rejection_dispatch.py` disabled, missing, wrong type, busy and restart | configurable |
| Planner model, role and origin | Existing `vlm_backends` and `vlm_role_backends` | Returned model, selected provider, call settlement and digest must agree. No new endpoint | Existing named roles | `test_planner_response_identity.py` matching and wrong model, repairs and failure | safety-bound |
| Prompt and response identity, grammar, participant list | Existing ledger width and typed audit stages | Prompt revisions, ordered IDs, normalized source coordinates and closed verdicts | [Registry](../prompts/README.md) and C13/C25 inventories | Bound preservation, reference audit, region property and stale proof tests | protocol-bound |
| Edit rights, query scope and receipt | Existing correction policy, selector tolerance and comparison roster | Preserve change grants, geometry, masks and sample consent. Check exact source target and compatibility on every use | Existing dev and Linux settings | User-reference audit and support-assembly boundary, ambiguity and outside-mask tests | safety-bound |
| Model artifacts and prompt fingerprints | Existing qualification manifests | Changed prompts invalidate earlier qualifications. No artifact or manifest rebound | Existing pinned profiles | Merged and standalone digest tests. Live requalification `not_run` | artifact-bound |
| Provider budgets, deadlines and retries | Existing call ledger, generator and admission policies | A multi-send plan is ineligible. No new budget, retry, provider or network call | Existing examples | Dispatch tests vary batching, attempts, admission and cancellation | configurable |
| Qwen shutdown budget | Existing `shutdown_timeout_seconds` | Earlier deadline wins. Process ownership retained on expiry. | Existing Qwen profiles | `test_qwen_warm_pool.py` missing and non-default shutdown budgets, `test_qwen_process_custody.py` boundary and expiry | configurable |
| Devices, precision, memory, concurrency, inference parameters and paths | Existing service, generator, storage and lifecycle settings | No change to device selection, workers, sampling, ownership or teardown | Existing examples | Config profiles, request size and generation runtime controls. No new operational values | configurable |
| Objects, language examples, boxes and replies | Tests only | Labelled synthetic inputs | CPU fixtures | Four new test files and the existing sample audit tests | test-only |

## Extensions 1050 and 1048 (R-090, R-206, R-260, R-261)

Contract and limits: [generation](../docs/generation-pipeline.md#local-planner-rejection-and-planner-unavailable-1050), [edit](../docs/editors.md#open-question-dispatch-1048), residuals in [implementation notes](../implementation-notes.md). The row above that says only the standalone Claude path has a response proof now holds for 1040 alone; the local planner has the digest proof of 1050. Both extensions are off in every committed profile and are CPU-only evidence (no live run).

| Key | Validation | Profiles | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| `generation_pipeline.dispatch_original_on_local_planner_schema_rejection` | Required strict boolean | `false`, six complete profiles, dev and Linux | `test_generation_original_dispatch_1050.py` (true admits, bound reply only) | missing and wrong type, every kept stop | configurable |
| `generation_pipeline.dispatch_original_on_planner_unavailable` | Required strict boolean | `false`, same profiles | same file (no reply, in-flight overrun) | missing and wrong type, late overrun, failures after a reply | configurable |
| `correction.planning_dispatch.after_open_questions` | Required strict boolean, `true` needs automatic review | `false`, 12 committed profiles | `test_planning_dispatch_path_a.py`, `_coordinator.py`, `_executor.py` | `test_planning_dispatch_config.py`, `_admission.py` (every kept stop, zero sends) | configurable |
| `correction.planning_dispatch.unplanned_with_user_scope` | Required strict boolean, `true` needs automatic review | `false`, same profiles | `test_planning_dispatch_path_b.py`, `test_a_true_key_loads_with_automatic_review_and_reaches_the_coordinator` | `test_a_missing_key_is_refused`, `test_a_non_boolean_key_is_refused`, `test_a_true_key_without_automatic_review_is_refused`, `test_planning_dispatch_path_b_refusals.py` | configurable |

## Handoff

- **Current status.** Offline implementation complete. The release runs above record the platform results.
- **What was already done.** Reviewed dispatch logic, targeted tests, control evidence, configuration and migration documentation.
- **What the next agent must do.** Retain separation of model interpretation, dispatch and verification. External enhancement remains a future API idea under 1039.
- **What must not be repeated.** Benchmark submissions, paid calls, model tuning and per-case fixes.
